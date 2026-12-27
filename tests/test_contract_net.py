"""Tests for nomorals.agents.contract_net (Workshop 3, slice 1)."""

import unittest

from nomorals.agents.agent_directory import (
    AgentDescriptor,
    AgentDirectory,
    Authority,
)
from nomorals.agents.contract_net import (
    Announcement,
    Bid,
    ContractError,
    announce,
    award,
)

NOW = 10_000.0


def agent(agent_id, capabilities, **kwargs):
    kwargs.setdefault("kind", "internal")
    kwargs.setdefault("presence", "ready")
    kwargs.setdefault("last_seen_s", NOW)
    kwargs.setdefault("source", "test_roster")
    return AgentDescriptor(agent_id=agent_id, capabilities=capabilities, **kwargs)


def directory():
    d = AgentDirectory(
        implications={"review_python": ["review_code"], "review_code": ["review"]}
    )
    d.register(agent("requester", ["review_code"]))
    d.register(agent("verifier", ["review_code"]))
    d.register(agent("author", ["review_code"]))
    d.register(agent("alpha", ["review_python"]))
    d.register(agent("beta", ["review_code"]))
    d.register(agent("gone", ["review_code"], presence="gone"))
    d.register(agent("docs", ["write_docs"]))
    return d


def announcement(**kwargs):
    kwargs.setdefault("task_id", "task-1")
    kwargs.setdefault("capability", "review_code")
    kwargs.setdefault("requester_id", "requester")
    return Announcement(**kwargs)


def bid(agent_id, **kwargs):
    kwargs.setdefault("task_id", "task-1")
    kwargs.setdefault("cost", 5.0)
    kwargs.setdefault("eta_s", 600.0)
    kwargs.setdefault("confidence", 0.8)
    return Bid(agent_id=agent_id, **kwargs)


class AnnounceTests(unittest.TestCase):
    def test_eligible_named_exclusions_named(self):
        result = announce(
            directory(),
            announcement(verifier_id="verifier", excluded_agent_ids=["author"]),
            now_s=NOW,
        )
        self.assertEqual(result.eligible_agent_ids, ("alpha", "beta"))
        reasons = {ex.agent_id: ex.reasons for ex in result.exclusions}
        self.assertIn("requester_cannot_win_own_task", reasons["requester"])
        self.assertIn(
            "verifier_cannot_win_task_it_verifies", reasons["verifier"]
        )
        self.assertIn("excluded_by_announcement", reasons["author"])
        self.assertTrue(any("presence" in r for r in reasons["gone"]))
        self.assertTrue(any("no_capability" in r for r in reasons["docs"]))

    def test_also_requires_via_implication(self):
        result = announce(
            directory(), announcement(also_requires=["review"]), now_s=NOW
        )
        # alpha review_python->review_code->review; beta review_code->review
        self.assertIn("alpha", result.eligible_agent_ids)
        self.assertIn("beta", result.eligible_agent_ids)
        result2 = announce(
            directory(),
            announcement(also_requires=["write_docs"]),
            now_s=NOW,
        )
        self.assertEqual(result2.eligible_agent_ids, ())
        self.assertIn("no eligible", result2.explanation)

    def test_verifier_must_differ_from_requester(self):
        with self.assertRaises(ContractError):
            announcement(verifier_id="requester")


class AwardTests(unittest.TestCase):
    def test_award_ranked_explainable_reserve(self):
        result = award(
            directory(),
            announcement(max_cost=10.0),
            [
                bid("beta", cost=9.0, confidence=0.5, eta_s=3600.0),
                bid("alpha", cost=2.0, confidence=0.9, eta_s=60.0),
            ],
            now_s=NOW,
        )
        self.assertEqual(result.status, "awarded")
        self.assertEqual(result.winner_agent_id, "alpha")
        self.assertEqual(result.reserve_agent_id, "beta")
        self.assertEqual(result.granted_authority, Authority.READ_ONLY)
        for entry in result.ranked:
            self.assertAlmostEqual(
                entry.score, sum(c.points for c in entry.components)
            )
        self.assertIn("margin over reserve", result.explanation)

    def test_independence_seats_cannot_win(self):
        result = award(
            directory(),
            announcement(verifier_id="verifier", excluded_agent_ids=["author"]),
            [bid("requester"), bid("verifier"), bid("author")],
            now_s=NOW,
        )
        self.assertEqual(result.status, "no_award")
        rejected = {r.agent_id: r.reasons for r in result.rejected}
        self.assertTrue(
            any("requester_cannot" in r for r in rejected["requester"])
        )
        self.assertTrue(any("verifier_cannot" in r for r in rejected["verifier"]))
        self.assertTrue(any("excluded" in r for r in rejected["author"]))

    def test_authority_above_ceiling_rejected_never_narrowed(self):
        result = award(
            directory(),
            announcement(authority_ceiling="workspace_write"),
            [bid("alpha", authority_requested="owner")],
            now_s=NOW,
        )
        self.assertEqual(result.status, "no_award")
        self.assertTrue(
            any("authority_above_ceiling" in r for r in result.rejected[0].reasons)
        )
        ok = award(
            directory(),
            announcement(authority_ceiling="operate"),
            [bid("alpha", authority_requested="workspace_write")],
            now_s=NOW,
        )
        self.assertEqual(ok.granted_authority, Authority.WORKSPACE_WRITE)

    def test_counter_offer_within_tolerance_no_award_yet(self):
        result = award(
            directory(),
            announcement(max_cost=10.0, counter_tolerance=0.25),
            [bid("alpha", cost=12.0)],
            now_s=NOW,
        )
        self.assertEqual(result.status, "counter_offer")
        self.assertIsNone(result.winner_agent_id)
        self.assertEqual(result.counter_offer.offered_cost, 10.0)
        self.assertEqual(result.counter_offer.bid_cost, 12.0)

    def test_over_cost_beyond_tolerance_rejected_named(self):
        result = award(
            directory(),
            announcement(max_cost=10.0, counter_tolerance=0.25),
            [bid("alpha", cost=20.0)],
            now_s=NOW,
        )
        self.assertEqual(result.status, "no_award")
        self.assertTrue(
            any("beyond_counter_tolerance" in r for r in result.rejected[0].reasons)
        )

    def test_eligibility_rechecked_at_award_time(self):
        d = directory()
        # alpha was fresh at announce; by award time it is stale.
        result = award(d, announcement(), [bid("alpha")], now_s=NOW + 10_000.0)
        self.assertEqual(result.status, "no_award")
        self.assertTrue(
            any("stale" in r for r in result.rejected[0].reasons),
            result.rejected,
        )

    def test_expired_announcement_and_bid(self):
        expired = award(
            directory(),
            announcement(expires_s=NOW - 1),
            [bid("alpha")],
            now_s=NOW,
        )
        self.assertEqual(expired.status, "expired")
        stale_bid = award(
            directory(),
            announcement(),
            [bid("alpha", expires_s=NOW - 1)],
            now_s=NOW,
        )
        self.assertEqual(stale_bid.status, "no_award")
        self.assertTrue(
            any("bid_expired" in r for r in stale_bid.rejected[0].reasons)
        )

    def test_wrong_task_unknown_agent_deadline_confidence(self):
        result = award(
            directory(),
            announcement(min_confidence=0.9, deadline_s=NOW + 60),
            [
                bid("alpha", task_id="other"),
                bid("ghost"),
                bid("beta", confidence=0.5, eta_s=3600.0),
            ],
            now_s=NOW,
        )
        self.assertEqual(result.status, "no_award")
        rejected = {r.agent_id: r.reasons for r in result.rejected}
        self.assertTrue(any("wrong_task" in r for r in rejected["alpha"]))
        self.assertTrue(any("unknown_agent" in r for r in rejected["ghost"]))
        self.assertTrue(
            any("confidence_below" in r for r in rejected["beta"])
        )
        self.assertTrue(any("eta_past_deadline" in r for r in rejected["beta"]))

    def test_duplicate_bid_latest_supersedes_named(self):
        result = award(
            directory(),
            announcement(),
            [bid("alpha", cost=100.0), bid("alpha", cost=1.0)],
            now_s=NOW,
        )
        self.assertEqual(result.status, "awarded")
        self.assertEqual(result.superseded_agent_ids, ("alpha",))
        self.assertEqual(result.ranked[0].bid.cost, 1.0)

    def test_no_bids_explains_itself(self):
        result = award(directory(), announcement(), [], now_s=NOW)
        self.assertEqual(result.status, "no_award")
        self.assertIn("no bids received", result.explanation)

    def test_tie_breaks_deterministically_by_agent_id(self):
        d = AgentDirectory()
        d.register(agent("zeta", ["review_code"]))
        d.register(agent("alpha", ["review_code"]))
        result = award(
            d,
            announcement(),
            [bid("zeta"), bid("alpha")],
            now_s=NOW,
        )
        self.assertEqual(result.winner_agent_id, "alpha")
        self.assertEqual(result.reserve_agent_id, "zeta")


class GarbageTests(unittest.TestCase):
    def test_garbage_refused_by_name(self):
        for make in (
            lambda: announcement(capability="has space"),
            lambda: announcement(max_cost=-1),
            lambda: announcement(counter_tolerance=2),
            lambda: announcement(min_confidence=True),
            lambda: bid("alpha", confidence=1.5),
            lambda: bid("alpha", cost=float("nan")),
            lambda: bid("alpha", authority_requested="superuser"),
            lambda: award(directory(), announcement(), ["not-a-bid"], now_s=NOW),
            lambda: award("nope", announcement(), [], now_s=NOW),
            lambda: announce(directory(), announcement(), now_s="soon"),
        ):
            with self.assertRaises(ContractError) as ctx:
                make()
            self.assertEqual(ctx.exception.code, "bad_input")

    def test_to_dict_round_trip_shape(self):
        result = award(directory(), announcement(), [bid("alpha")], now_s=NOW)
        payload = result.to_dict()
        self.assertEqual(payload["status"], "awarded")
        self.assertEqual(payload["winner_agent_id"], "alpha")
        self.assertEqual(payload["ranked"][0]["bid"]["agent_id"], "alpha")


if __name__ == "__main__":
    unittest.main()
