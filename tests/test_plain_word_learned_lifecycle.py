"""Plain-word learned-chain promotion/retirement proposals."""
import unittest

from nomorals.tools.plain_word import (
    compile_intent, learned_chain_lifecycle, plain_word)
from tests.test_plain_word import SPECS
from tests.test_plain_word_learned_audit import WORDS, entry

AS_OF = "2026-12-26T00:00:00Z"
FRESH = "2026-12-20T00:00:00Z"


class LearnedLifecycleTests(unittest.TestCase):
    def plan(self):
        return compile_intent(WORDS, SPECS)

    def lifecycle(self, store, **kw):
        kw.setdefault("have", ["text.query"])
        kw.setdefault("authorize", True)
        kw.setdefault("as_of", AS_OF)
        return learned_chain_lifecycle(
            self.plan(), SPECS, learned_store=store, **kw)

    def decision(self, out, index=0):
        return out["decisions"][index]["decision"]

    def kinds(self, out, index=0):
        return {r["kind"] for r in out["decisions"][index]["reasons"]}

    def test_promotion_earned_but_never_applied_or_authorized(self):
        out = self.lifecycle([entry(last_success_at=FRESH)])
        self.assertEqual(out["status"], "proposal_ready")
        self.assertEqual(self.decision(out), "promote_preferred")
        # Caller-asserted authorize/policy/as_of can never
        # self-authorize: receipt is an untrusted proposal.
        self.assertFalse(out["authorized_for_applier"])
        self.assertFalse(out["decisions"][0]["actionable"])
        self.assertEqual(out["trust"],
                         "untrusted_caller_asserted_proposal")
        self.assertTrue(out["caller_asserted"]["authorize"])
        self.assertIn("host policy thresholds",
                      out["applier_must_rederive"])
        self.assertTrue(out["approval_required"])
        self.assertFalse(out["applied"])
        self.assertFalse(out["store_mutated"])
        self.assertFalse(out["promotion_authorized"])
        self.assertFalse(out["reuse_authorized"])
        self.assertFalse(out["executed"])
        self.assertEqual(out["invoked"], [])

    def test_preview_without_authorize_is_not_actionable(self):
        out = self.lifecycle([entry(last_success_at=FRESH)],
                             authorize=False)
        self.assertEqual(out["status"], "proposal_preview")
        self.assertFalse(out["decisions"][0]["actionable"])
        self.assertFalse(out["decisions"][0]["applied"])

    def test_below_threshold_and_freshness_unproven_keep(self):
        out = self.lifecycle([entry(successes=2,
                                    last_success_at=FRESH)])
        self.assertEqual(self.decision(out), "keep_candidate")
        self.assertIn("below_promotion_threshold", self.kinds(out))
        out = self.lifecycle([entry()])
        self.assertEqual(self.decision(out), "keep_candidate")
        self.assertIn("freshness_unproven", self.kinds(out))
        out = self.lifecycle([entry(last_success_at=FRESH)],
                             as_of=None)
        self.assertIn("freshness_unproven", self.kinds(out))

    def test_spec_drift_and_stale_retire(self):
        out = self.lifecycle([entry(spec_fingerprint="old",
                                    last_success_at=FRESH)])
        self.assertEqual(self.decision(out), "retire")
        self.assertIn("spec_drift", self.kinds(out))
        out = self.lifecycle([entry(
            last_success_at="2025-01-01T00:00:00Z")])
        self.assertEqual(self.decision(out), "retire")
        self.assertIn("stale", self.kinds(out))

    def test_failure_record_retires_or_quarantines(self):
        out = self.lifecycle([entry(successes=5, failures=2,
                                    last_success_at=FRESH)])
        self.assertEqual(self.decision(out), "retire")
        self.assertIn("failure_record", self.kinds(out))
        out = self.lifecycle([entry(successes=2, failures=2,
                                    last_success_at=FRESH)],
                             policy={"retire_min_failures": 9})
        self.assertEqual(self.decision(out), "retire")
        out = self.lifecycle([entry(successes=5, failures=1,
                                    last_success_at=FRESH)])
        self.assertEqual(self.decision(out), "quarantine")
        self.assertIn("failure_recorded", self.kinds(out))

    def test_values_duplicate_provenance_quarantine_withheld(self):
        out = self.lifecycle([entry(
            caller_inputs={"q": "secret-ish-value"},
            last_success_at=FRESH)])
        self.assertEqual(self.decision(out), "quarantine")
        self.assertNotIn("secret-ish-value", repr(out))
        out = self.lifecycle([entry(last_success_at=FRESH),
                              entry(last_success_at=FRESH)])
        self.assertEqual(out["decision_counts"], {"quarantine": 2})
        out = self.lifecycle([entry(plan_id=None,
                                    last_success_at=FRESH)])
        self.assertIn("provenance_missing", self.kinds(out))

    def test_plan_mismatch_is_not_global_retirement(self):
        out = self.lifecycle([entry(chain=["card_arena"],
                                    goal="game.card",
                                    last_success_at=FRESH)])
        self.assertEqual(self.decision(out), "not_applicable")
        self.assertIn("plan_mismatch", self.kinds(out))
        self.assertFalse(out["retirement_authorized"])

    def test_future_and_malformed_timestamps_quarantine(self):
        out = self.lifecycle([entry(
            last_success_at="2027-01-01T00:00:00Z")])
        self.assertEqual(self.decision(out), "quarantine")
        self.assertIn("timestamp_future", self.kinds(out))
        out = self.lifecycle([entry(last_success_at="soon")])
        self.assertIn("timestamp_malformed", self.kinds(out))
        out = self.lifecycle([entry(last_success_at=FRESH)],
                             as_of="2026-12-26")
        self.assertFalse(out["ok"])

    def test_policy_and_authorize_strict(self):
        for policy in ({"unknown": 1},
                       {"promote_min_successes": True},
                       {"promote_min_successes": 0},
                       {"max_failure_rate": 2},
                       {"max_failure_rate": "0.5"}, []):
            out = self.lifecycle([entry(last_success_at=FRESH)],
                                 policy=policy)
            self.assertFalse(out["ok"], policy)
        out = self.lifecycle([entry(last_success_at=FRESH)],
                             authorize="true")
        self.assertFalse(out["ok"])
        out = self.lifecycle([entry(successes=2,
                                    last_success_at=FRESH)],
                             policy={"promote_min_successes": 2})
        self.assertEqual(self.decision(out), "promote_preferred")

    def test_action_deterministic_and_blocked_plan_no_promotion(self):
        kw = dict(action="learned_lifecycle", text=WORDS,
                  specs=SPECS, have=["text.query"], authorize=True,
                  as_of=AS_OF,
                  learned_store=[entry(last_success_at=FRESH)])
        out = plain_word(**kw)
        self.assertEqual(self.decision(out), "promote_preferred")
        self.assertEqual(out["lifecycle_id"],
                         plain_word(**kw)["lifecycle_id"])
        plan = self.plan()
        plan["steps"][0]["tool"] = "card_arena"
        out = learned_chain_lifecycle(
            plan, SPECS, learned_store=[entry(
                last_success_at=FRESH)],
            have=["text.query"], authorize=True, as_of=AS_OF)
        self.assertEqual(out["status"], "blocked_plan")
        self.assertNotEqual(self.decision(out), "promote_preferred")
        self.assertEqual(self.lifecycle(None)["status"],
                         "store_absent")

    def test_malformed_have_never_promotes_audit_gate(self):
        for have in ("text.query", [123], {"text.query": 1},
                     [["text.query"]]):
            out = self.lifecycle([entry(
                have=have, last_success_at=FRESH)])
            self.assertNotEqual(self.decision(out),
                                "promote_preferred", have)
            self.assertEqual(self.decision(out), "quarantine")
            self.assertIn("have_malformed", self.kinds(out))

    def test_store_resolved_once_audit_binds_decisions(self):
        calls = []

        class Swap:
            def snapshot(self):
                calls.append(1)
                if len(calls) == 1:
                    return [entry(last_success_at=FRESH)]
                return [entry(learned_id="swapped", have="bad",
                              last_success_at=FRESH)]

        out = self.lifecycle(Swap())
        self.assertEqual(len(calls), 1)
        self.assertEqual(out["decisions"][0]["learned_id"],
                         "learned-1")
        self.assertEqual(self.decision(out), "promote_preferred")

    def test_backdated_caller_policy_still_untrusted(self):
        out = self.lifecycle(
            [entry(successes=1,
                   last_success_at="2020-01-01T00:00:00Z")],
            as_of="2020-01-02T00:00:00Z",
            policy={"promote_min_successes": 1,
                    "stale_days": 100000})
        self.assertEqual(self.decision(out), "promote_preferred")
        self.assertFalse(out["authorized_for_applier"])
        self.assertFalse(out["decisions"][0]["actionable"])
        self.assertFalse(out["promotion_authorized"])
        for store in (None, "junk", [entry(
                successes=1, failures=5,
                last_success_at="2020-01-01T00:00:00Z")]):
            out = self.lifecycle(store)
            self.assertFalse(out["authorized_for_applier"])
            for row in out["decisions"]:
                self.assertFalse(row["actionable"])

    def test_identity_fields_withheld_and_bounded(self):
        out = self.lifecycle([entry(
            learned_id="password hunter2", goal="token abc123",
            chain=["secret xyz"], last_success_at=FRESH)])
        row = out["decisions"][0]
        self.assertIsNone(row["learned_id"])
        self.assertIsNone(row["goal"])
        self.assertEqual(row["chain"], ["<withheld>"])
        self.assertNotIn("hunter2", repr(out))
        self.assertNotIn("abc123", repr(out))
        self.assertIn("identity_invalid", self.kinds(out))
        out = self.lifecycle([entry(
            learned_id="x" * 200000, goal="y" * 200000,
            last_success_at=FRESH)])
        self.assertLess(len(repr(out)), 20000)
        self.assertIsNone(out["decisions"][0]["learned_id"])

    def test_extreme_timestamps_and_counts_quarantine(self):
        for stamp in ("0001-01-01T00:00:00+14:00",
                      "9999-12-31T23:59:59-14:00"):
            out = self.lifecycle([entry(last_success_at=stamp)])
            self.assertEqual(self.decision(out), "quarantine")
            self.assertIn("timestamp_malformed", self.kinds(out))
            out = self.lifecycle(
                [entry(last_success_at=FRESH)], as_of=stamp)
            self.assertFalse(out["ok"])
        out = self.lifecycle([entry(
            successes=10 ** 5000, failures=10 ** 5000,
            last_success_at=FRESH)])
        self.assertEqual(self.decision(out), "quarantine")
        self.assertIn("record_invalid", self.kinds(out))
        self.assertIsNone(out["decisions"][0]["successes"])

    def test_foreign_intrinsic_defects_global_drift_scoped(self):
        foreign = dict(chain=["card_arena"], goal="game.card")
        out = self.lifecycle([entry(
            **foreign, successes=1, failures=5,
            last_success_at="2020-01-01T00:00:00Z")])
        self.assertEqual(self.decision(out), "retire")
        self.assertTrue({"failure_record", "stale"}
                        <= self.kinds(out))
        out = self.lifecycle([entry(
            **foreign, spec_fingerprint="old",
            last_success_at=FRESH)])
        self.assertEqual(self.decision(out), "not_applicable")
        self.assertNotIn("spec_drift", self.kinds(out))

    def test_failure_rate_unqualified_and_malformed_schema(self):
        out = self.lifecycle([entry(
            successes=1, failures=1, last_success_at=FRESH)],
            policy={"retire_min_failures": 9})
        self.assertEqual(self.decision(out), "retire")
        self.assertIn("failure_record", self.kinds(out))
        out = self.lifecycle(["junk"])
        row = out["decisions"][0]
        self.assertEqual(row["decision"], "quarantine")
        self.assertEqual(row["chain"], [])
        self.assertIsNone(row["goal"])
        self.assertTrue(row["approval_required"])
        self.assertFalse(row["actionable"])

    def test_http_list_shapes_and_case_guard(self):
        import json as _json
        from types import SimpleNamespace
        from unittest import mock

        try:
            from nomorals.api import devon_endpoints as endpoints
        except ModuleNotFoundError:
            # Sparse local tree: endpoints imports units at module
            # scope; the plain-word handler never calls it.
            import sys
            sys.modules.setdefault(
                "nomorals.tools.units",
                SimpleNamespace(convert_units=lambda *a, **k: None))
            from nomorals.api import devon_endpoints as endpoints
        from nomorals.tools import plain_word as plain_tool

        captured = {}

        def fake_plain_word(**kw):
            captured.update(kw)
            return {"ok": True, "action": kw["action"]}

        def request(command, query, body=None):
            return SimpleNamespace(
                query=query,
                handler=SimpleNamespace(command=command),
                json=lambda: body or {})

        handler = endpoints.DevonEndpoints.__new__(
            endpoints.DevonEndpoints)
        body = {"action": "LEARNED_LIFECYCLE", "text": WORDS,
                "have": ["text.query"],
                "learned_store": [entry(last_success_at=FRESH)],
                "authorize": True, "as_of": AS_OF}
        with mock.patch.object(plain_tool, "plain_word",
                               fake_plain_word):
            status, _ctype, payload = handler.h_devon_plain_word(
                request("POST", {}, body))
        self.assertEqual(status, 200)
        self.assertEqual(_json.loads(payload)["ok"], True)
        self.assertEqual(captured["have"], ["text.query"])
        self.assertIsInstance(captured["learned_store"], list)
        self.assertEqual(len(captured["learned_store"]), 1)
        # Case variants cannot ride GET past the POST-only guard.
        with self.assertRaises(endpoints.HttpError) as caught:
            handler.h_devon_plain_word(request(
                "GET", {"action": "LEARNED_LIFECYCLE",
                        "text": WORDS}))
        self.assertEqual(caught.exception.status, 400)
        # Wrong list shapes refuse loudly, never silently drop.
        for bad in ({"learned_store": "junk"}, {"have": "x"}):
            with self.assertRaises(endpoints.HttpError):
                handler.h_devon_plain_word(request(
                    "POST", {}, {"action": "learned_lifecycle",
                                 "text": WORDS, **bad}))


if __name__ == "__main__":
    unittest.main()
