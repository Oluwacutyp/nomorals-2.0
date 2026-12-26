import unittest

from nomorals.agents.stigmergy import (
    deposit_trace, prune_traces, reinforce_outcome, route_help,
    trace_strength)

NOW = 1_000_000.0
DAY = 86400.0


def helper(hid, **kw):
    base = {"id": hid, "presence": "available", "last_seen_s": NOW - 10,
            "load": 0, "capacity": 3, "capabilities": ["media"],
            "authority": "operate", "price": 0, "recent_assignments": 0}
    base.update(kw)
    return base


def trace(hid, kind="success", age_s=DAY, topic="media", **kw):
    base = {"helper": hid, "topic": topic, "kind": kind,
            "at_s": NOW - age_s, "verified": True}
    base.update(kw)
    return base


REQ = {"id": "help-1", "requester": "ana", "topic": "media",
       "capability": "media"}


class TraceStrength(unittest.TestCase):
    def test_decay_half_life(self):
        fresh = trace_strength([trace("bo", age_s=0)], helper="bo",
                               topic="media", now_s=NOW)
        aged = trace_strength([trace("bo", age_s=7 * DAY)], helper="bo",
                              topic="media", now_s=NOW)
        self.assertAlmostEqual(fresh["strength"], 1.0)
        self.assertAlmostEqual(aged["strength"], 0.5, places=5)

    def test_stale_and_future_traces_named_not_counted(self):
        # Seed fault: a stale mountain resurrecting a gone helper.
        ledger = [trace("bo", age_s=90 * DAY) for _ in range(5)]
        ledger.append(trace("bo", age_s=-DAY))  # future-dated
        r = trace_strength(ledger, helper="bo", topic="media", now_s=NOW)
        self.assertEqual(r["strength"], 0.0)
        self.assertEqual(r["traces_stale"], 5)
        self.assertEqual(r["traces_future"], 1)

    def test_empty_ledger_is_no_traces_not_vacuous_zero(self):
        r = trace_strength([], helper="bo", topic="media", now_s=NOW)
        self.assertEqual(r["verdict"], "no_traces")

    def test_sign_flipped_trace_refused(self):
        r = trace_strength([trace("bo", kind="failure", weight=2.0)],
                           helper="bo", topic="media", now_s=NOW)
        self.assertEqual(r["verdict"], "bad_input")

    def test_garbage_refused(self):
        for bad in ({"helper": ""}, {"topic": None}, {"now_s": True},
                    {"now_s": float("nan")}):
            kw = {"helper": "bo", "topic": "media", "now_s": NOW}
            kw.update(bad)
            self.assertEqual(
                trace_strength([], **kw)["verdict"], "bad_input", bad)


class DepositAndReinforce(unittest.TestCase):
    def test_deposit_does_not_mutate_input(self):
        ledger = [trace("bo")]
        r = deposit_trace(ledger, helper="cy", topic="media",
                          kind="presence", at_s=NOW)
        self.assertEqual(r["verdict"], "deposited")
        self.assertEqual(len(ledger), 1)
        self.assertEqual(len(r["traces"]), 2)

    def test_unverified_success_half_weight_named(self):
        r = reinforce_outcome([], helper="bo", topic="media",
                              outcome="success", at_s=NOW, verified=False)
        self.assertEqual(r["deposited_weight"], 0.5)
        self.assertIn("unverified_success_half_weight", r["notes"])
        v = reinforce_outcome([], helper="bo", topic="media",
                              outcome="success", at_s=NOW, verified=True)
        self.assertEqual(v["deposited_weight"], 1.0)

    def test_self_reported_failure_full_negative(self):
        r = reinforce_outcome([], helper="bo", topic="media",
                              outcome="failure", at_s=NOW, verified=False)
        self.assertEqual(r["deposited_weight"], -1.5)

    def test_prune_names_stale_keeps_future_anomaly(self):
        ledger = [trace("bo", age_s=90 * DAY), trace("bo", age_s=DAY),
                  trace("bo", age_s=-DAY)]
        r = prune_traces(ledger, now_s=NOW)
        self.assertEqual(r["pruned_stale"], 1)
        self.assertEqual(r["kept"], 2)
        self.assertEqual(r["future_anomalies"], 1)


class RouteHelp(unittest.TestCase):
    def test_strongest_fresh_trace_wins_requester_excluded(self):
        ledger = [trace("bo") for _ in range(3)] + [trace("cy")]
        r = route_help(REQ, [helper("ana"), helper("bo"), helper("cy")],
                       ledger, now_s=NOW)
        self.assertEqual(r["verdict"], "routed")
        self.assertEqual(r["routed_to"], "bo")
        self.assertEqual(r["reserve"], "cy")
        self.assertTrue(any(e["helper"] == "ana"
                            and "requester_self" in e["reasons"]
                            for e in r["exclusions"]))

    def test_strong_trace_cannot_resurrect_offline_or_full(self):
        # Seed fault: identity checked at deposit time, not route time.
        ledger = [trace("bo") for _ in range(10)]
        r = route_help(REQ, [helper("bo", presence="offline"),
                             helper("cy", load=3, capacity=3),
                             helper("di")], ledger, now_s=NOW)
        self.assertEqual(r["routed_to"], "di")
        reasons = {e["helper"]: e["reasons"] for e in r["exclusions"]}
        self.assertIn("offline", reasons["bo"])
        self.assertIn("at_capacity", reasons["cy"])

    def test_negative_trace_repels(self):
        ledger = [trace("bo", kind="failure") for _ in range(3)]
        r = route_help(REQ, [helper("bo"), helper("cy")], ledger,
                       now_s=NOW)
        self.assertEqual(r["routed_to"], "cy")
        bo = [c for c in r["candidates"] if c["helper"] == "bo"][0]
        self.assertLess(bo["components"]["trace_strength"], 0)

    def test_herding_penalty_spreads_load(self):
        # Seed fault: every request herds onto the strongest trace.
        ledger = [trace("bo") for _ in range(4)] + \
                 [trace("cy") for _ in range(3)]
        r = route_help(REQ, [helper("bo", recent_assignments=10),
                             helper("cy")], ledger, now_s=NOW)
        self.assertEqual(r["routed_to"], "cy")

    def test_exploration_keeps_newcomer_reachable(self):
        ledger = [trace("bo") for _ in range(2)]
        r = route_help(REQ, [helper("bo"), helper("new")], ledger,
                       now_s=NOW)
        comps = {c["helper"]: c["components"] for c in r["candidates"]}
        self.assertGreater(comps["new"]["exploration"],
                           comps["bo"]["exploration"])
        urgent = route_help({**REQ, "urgency": "urgent"},
                            [helper("bo"), helper("new")], ledger,
                            now_s=NOW)
        u = {c["helper"]: c["components"] for c in urgent["candidates"]}
        self.assertLess(u["new"]["exploration"],
                        comps["new"]["exploration"])
        self.assertIn("urgent_exploration_reduced", urgent["notes"])

    def test_authority_and_price_are_bounds_not_negotiations(self):
        r = route_help({**REQ, "required_authority": "operate",
                        "budget": 5},
                       [helper("bo", authority="read_only"),
                        helper("cy", price=9), helper("di", price=5)],
                       [], now_s=NOW)
        self.assertEqual(r["routed_to"], "di")
        reasons = {e["helper"]: e["reasons"] for e in r["exclusions"]}
        self.assertTrue(any(x.startswith("authority_below_required")
                            for x in reasons["bo"]))
        self.assertTrue(any(x.startswith("price_above_budget")
                            for x in reasons["cy"]))

    def test_stale_presence_and_unknown_excluded_named(self):
        r = route_help(REQ, [helper("bo", last_seen_s=NOW - 7200),
                             helper("cy", presence="unknown"),
                             helper("di", last_seen_s=None)],
                       [], now_s=NOW)
        self.assertEqual(r["verdict"], "no_route")
        self.assertTrue(r["unblock"])
        reasons = {e["helper"]: e["reasons"] for e in r["exclusions"]}
        self.assertTrue(any(x.startswith("stale_presence")
                            for x in reasons["bo"]))
        self.assertIn("presence_unknown", reasons["cy"])
        self.assertIn("presence_unstamped", reasons["di"])

    def test_no_helpers_is_named_no_route(self):
        r = route_help(REQ, [], [], now_s=NOW)
        self.assertEqual(r["verdict"], "no_route")
        self.assertTrue(r["unblock"])

    def test_duplicate_helper_and_garbage_refused(self):
        r = route_help(REQ, [helper("bo"), helper("bo")], [], now_s=NOW)
        self.assertEqual(r["verdict"], "bad_input")
        self.assertEqual(route_help({"topic": "media"}, [], [],
                                    now_s=NOW)["verdict"], "bad_input")
        self.assertEqual(route_help(REQ, [helper("bo", load=True)], [],
                                    now_s=NOW)["verdict"], "bad_input")
        self.assertEqual(route_help(REQ, "bo", [], now_s=NOW)["verdict"],
                         "bad_input")

    def test_deterministic_tie_break_by_name(self):
        r = route_help(REQ, [helper("zo"), helper("al")], [], now_s=NOW)
        self.assertEqual(r["routed_to"], "al")


if __name__ == "__main__":
    unittest.main()
