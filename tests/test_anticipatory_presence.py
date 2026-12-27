"""Wave-3 anticipatory presence + host sovereignty tests.

Signals are closed-kind with provenance/freshness; presence unknown
stays unknown; proposals never self-authorize; only the host can
consent; consent is scoped/risk-capped/expiring and hash-chained;
authorize checks and never executes; policy (kill switch, quiet
hours, surfaces, egress) outranks consent.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from nomorals.tools.anticipatory_presence import (  # noqa: E402
    anticipatory_presence,
    authorize,
    make_proposal,
    normalize_policy,
    presence_state,
    record_consent,
    validate_signal,
    verify_receipts,
)

NOW = 1_800_000_000


def _signal(kind="user_message", age=60, **extra):
    return {"kind": kind, "source": "chat", "observed_at": NOW - age,
            "confidence": 0.9, **extra}


def _proposal(**extra):
    payload = {"category": "prepare", "title": "Morning brief",
               "action_summary": "Prepare a brief in chat",
               "surface": "chat", "risk": "low", "reversible": True,
               "signals": [_signal("routine_window", age=300)]}
    payload.update(extra)
    return make_proposal(payload, now=NOW)


def _policy(**extra):
    base = {"host_id": "anu", "max_risk": "medium",
            "allowed_surfaces": ["chat", "notification"]}
    base.update(extra)
    return base


class SignalTests(unittest.TestCase):
    def test_fresh_signal_named_provenance(self):
        out = validate_signal(_signal(), now=NOW)
        self.assertTrue(out["ok"])
        self.assertTrue(out["fresh"])
        self.assertIn("chat", out["provenance"])

    def test_stale_signal_named_not_hidden(self):
        out = validate_signal(_signal(age=99999), now=NOW)
        self.assertTrue(out["ok"])
        self.assertEqual(out["freshness"], "stale")

    def test_unknown_kind_refused_closed_set(self):
        out = validate_signal(_signal("emotion_sad"), now=NOW)
        self.assertFalse(out["ok"])
        self.assertIn("closed set", out["error"])

    def test_future_signal_refused(self):
        out = validate_signal(_signal(age=-9999), now=NOW)
        self.assertFalse(out["ok"])

    def test_secret_key_refused_and_sensitive_summary_withheld(self):
        bad = validate_signal(_signal(api_key="x"), now=NOW)
        self.assertEqual(bad["error_kind"], "refused")
        out = validate_signal(
            _signal(summary="private note", sensitivity="sensitive"),
            now=NOW)
        self.assertIsNone(out["summary"])
        self.assertTrue(out["summary_hash"])

    def test_bool_confidence_refused(self):
        out = validate_signal(_signal(confidence=True), now=NOW)
        self.assertFalse(out["ok"])


class PresenceTests(unittest.TestCase):
    def test_active_from_fresh_message(self):
        out = presence_state([_signal()], now=NOW)
        self.assertEqual(out["state"], "active")
        self.assertGreater(out["interruptibility"], 0.5)

    def test_unknown_when_no_fresh_evidence(self):
        out = presence_state([_signal(age=99999)], now=NOW)
        self.assertEqual(out["state"], "unknown")
        self.assertEqual(out["confidence"], 0.0)

    def test_quiet_hours_cap_interruptibility(self):
        policy = _policy(quiet_hours={"start": "00:00", "end": "23:59"})
        out = presence_state([_signal()], now=NOW, policy=policy)
        self.assertTrue(out["quiet_hours_now"])
        self.assertLessEqual(out["interruptibility"], 0.05)


class ProposalTests(unittest.TestCase):
    def test_proposal_never_self_authorized(self):
        out = _proposal()
        self.assertTrue(out["ok"])
        self.assertFalse(out["self_authorized"])
        self.assertEqual(out["status"], "proposed")
        self.assertEqual(out["basis"]["fresh_signals"], 1)

    def test_no_signals_basis_named_zero_confidence(self):
        out = _proposal(signals=[])
        self.assertEqual(out["basis"]["confidence"], 0.0)
        self.assertIn("caller-asserted", out["basis"]["note"])

    def test_external_needs_destination_and_exact_consent(self):
        bad = _proposal(surface="external", external=True)
        self.assertFalse(bad["ok"])
        out = _proposal(surface="external", external=True,
                        destination="https://example.invalid/hook",
                        data_kinds=["documents"])
        self.assertEqual(out["required_consent"]["scope"],
                         "exact_proposal")

    def test_deterministic_proposal_id(self):
        self.assertEqual(_proposal()["proposal_id"],
                         _proposal()["proposal_id"])


class ConsentAuthorizeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = str(Path(self.tmp.name) / "consent.json")

    def tearDown(self):
        self.tmp.cleanup()

    def _approve(self, proposal, **extra):
        payload = {"host_id": "anu", "actor_id": "anu",
                   "decision": "approve", "scope": "exact_proposal",
                   "proposal_id": proposal["proposal_id"],
                   "max_risk": proposal["risk"],
                   "destination": proposal["destination"],
                   "data_kinds": proposal["data_kinds"],
                   "store_path": self.store}
        payload.update(extra)
        return record_consent(payload, now=NOW)

    def test_only_host_can_consent(self):
        out = self._approve(_proposal(), actor_id="devon")
        self.assertEqual(out["error_kind"], "refused")

    def test_approve_then_authorize_never_executes(self):
        proposal = _proposal()
        receipt = self._approve(proposal)
        self.assertTrue(receipt["ok"], receipt)
        out = authorize({"proposal": proposal, "policy": _policy(),
                         "store_path": self.store}, now=NOW)
        self.assertTrue(out["allowed"], out)
        self.assertFalse(out["executed"])
        self.assertEqual(out["consent_receipt_id"],
                         receipt["receipt"]["receipt_id"])

    def test_no_consent_no_authorization(self):
        out = authorize({"proposal": _proposal(), "policy": _policy(),
                         "store_path": self.store}, now=NOW)
        self.assertFalse(out["allowed"])
        self.assertTrue(any("no live host consent" in b
                            for b in out["blockers"]))

    def test_deny_blocks_even_with_approve(self):
        proposal = _proposal()
        self._approve(proposal)
        record_consent(
            {"host_id": "anu", "actor_id": "anu", "decision": "deny",
             "proposal_id": proposal["proposal_id"],
             "store_path": self.store}, now=NOW)
        out = authorize({"proposal": proposal, "policy": _policy(),
                         "store_path": self.store}, now=NOW)
        self.assertFalse(out["allowed"])

    def test_revoke_removes_coverage(self):
        proposal = _proposal()
        receipt = self._approve(proposal)
        record_consent(
            {"host_id": "anu", "actor_id": "anu", "decision": "revoke",
             "proposal_id": proposal["proposal_id"],
             "target_receipt_id": receipt["receipt"]["receipt_id"],
             "store_path": self.store}, now=NOW)
        out = authorize({"proposal": proposal, "policy": _policy(),
                         "store_path": self.store}, now=NOW)
        self.assertFalse(out["allowed"])

    def test_kill_switch_outranks_consent(self):
        proposal = _proposal()
        self._approve(proposal)
        out = authorize(
            {"proposal": proposal,
             "policy": _policy(kill_switch=True),
             "store_path": self.store}, now=NOW)
        self.assertFalse(out["allowed"])
        self.assertTrue(any("kill switch" in b for b in out["blockers"]))

    def test_standing_consent_needs_policy_opt_in(self):
        proposal = _proposal()
        record_consent(
            {"host_id": "anu", "actor_id": "anu", "decision": "approve",
             "scope": "standing", "category": "prepare",
             "surface": "chat", "max_risk": "low",
             "store_path": self.store}, now=NOW)
        denied = authorize({"proposal": proposal, "policy": _policy(),
                            "store_path": self.store}, now=NOW)
        self.assertFalse(denied["allowed"])
        allowed = authorize(
            {"proposal": proposal,
             "policy": _policy(standing_consent_allowed=True),
             "store_path": self.store}, now=NOW)
        self.assertTrue(allowed["allowed"], allowed)

    def test_standing_high_risk_refused(self):
        out = record_consent(
            {"host_id": "anu", "actor_id": "anu", "decision": "approve",
             "scope": "standing", "category": "prepare",
             "surface": "chat", "max_risk": "high",
             "store_path": self.store}, now=NOW)
        self.assertEqual(out["error_kind"], "refused")

    def test_chain_tamper_detected(self):
        proposal = _proposal()
        self._approve(proposal)
        data = json.loads(Path(self.store).read_text())
        data["receipts"][0]["decision"] = "deny"
        verdict = verify_receipts(data["receipts"])
        self.assertFalse(verdict["valid"])
        self.assertEqual(verdict["broken_at"], 0)

    def test_expired_consent_does_not_cover(self):
        proposal = _proposal()
        self._approve(proposal, expires_at=NOW + 60)
        out = authorize({"proposal": proposal, "policy": _policy(),
                         "store_path": self.store}, now=NOW + 3600)
        self.assertFalse(out["allowed"])


class PolicyAndSurfaceTests(unittest.TestCase):
    def test_policy_defaults_deny_by_default(self):
        out = normalize_policy({"host_id": "anu"})
        self.assertEqual(out["max_risk"], "low")
        self.assertEqual(out["allowed_surfaces"], ["chat"])
        self.assertEqual(out["egress_destinations"], [])
        self.assertFalse(out["standing_consent_allowed"])

    def test_tool_surface_json_payload(self):
        out = anticipatory_presence(
            "presence",
            json.dumps({"signals": [_signal()]}), now=NOW)
        self.assertEqual(out["state"], "active")
        bad = anticipatory_presence("presence", "{not json", now=NOW)
        self.assertFalse(bad["ok"])


if __name__ == "__main__":
    unittest.main()
