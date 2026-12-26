"""Ceiling-pin audit: re-derive the rehearsal receipt, trust nothing.

Stacked on PR #116's rehearsal. These tests prove the audit
re-derives the receipt from plan + census + artifact and refuses
tamper (un-rehashed and rehashed), drift, stale heads, forged
outcomes, smuggled fields, invented blockers, safety-claim lies,
broken/replayed audit chains — while the real census stays
byte-identical and no ``--apply`` exists. A faithfully blocked
rehearsal receipt audits clean: the audit verdict is about the
receipt's fidelity, not about the pin being ready.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import tempfile
import unittest

from nomorals.tools.ceiling_pin_audit import (
    AUDIT_BLOCKERS,
    audit_ceiling_pin_rehearsal,
    is_known_audit_blocker,
    main,
    render_audit,
    verify_audit_chain,
)
from nomorals.tools.ceiling_pin_execution import (
    build_ceiling_pin_execution_plan,
)
from nomorals.tools.ceiling_pin_rehearsal import (
    rehearse_ceiling_pin_apply,
)
from tests.registry_census import (
    SCHEMA_DELEGATED_BASELINE_TOOLS,
    TOOL_CENSUS,
)
from tests.test_ceiling_pin_execution import HEAD, OTHER_HEAD, REF
from tests.test_ceiling_pin_execution import _artifact, _census, _run


def _census_full(current="None"):
    return _census(current) + f"\nTOOL_CENSUS = {TOOL_CENSUS}\n"


def _plan(census=None, text=None):
    return build_ceiling_pin_execution_plan(
        _artifact() if text is None else text,
        census_source=_census_full() if census is None else census,
        expected_head=HEAD, current_head=HEAD, run=_run(),
        dispatch_ref=REF, baseline=SCHEMA_DELEGATED_BASELINE_TOOLS,
        expected_tools=TOOL_CENSUS)


def _receipt(plan=None, census=None, text=None, **kwargs):
    kwargs.setdefault("current_head", HEAD)
    return rehearse_ceiling_pin_apply(
        _plan() if plan is None else plan,
        census_source=_census_full() if census is None else census,
        artifact_text=_artifact() if text is None else text, **kwargs)


def _audit(plan=None, receipt=None, census=None, text=None, **kwargs):
    kwargs.setdefault("current_head", HEAD)
    return audit_ceiling_pin_rehearsal(
        _plan() if plan is None else plan,
        _receipt() if receipt is None else receipt,
        census_source=_census_full() if census is None else census,
        artifact_text=_artifact() if text is None else text, **kwargs)


def _rehash_receipt(body):
    body = {k: v for k, v in body.items() if k != "receipt_sha256"}
    canonical = json.dumps(body, sort_keys=True,
                           separators=(",", ":")).encode()
    body["receipt_sha256"] = hashlib.sha256(canonical).hexdigest()
    return body


def _rehash_audit(body):
    body = {k: v for k, v in body.items() if k != "audit_sha256"}
    canonical = json.dumps(body, sort_keys=True,
                           separators=(",", ":")).encode()
    body["audit_sha256"] = hashlib.sha256(canonical).hexdigest()
    return body


class CeilingPinAuditTests(unittest.TestCase):
    def test_faithful_receipt_audits_clean(self):
        audit = _audit()
        self.assertTrue(audit.ok, audit.blockers)
        self.assertEqual(audit.as_dict()["verdict"], "audit_passed")
        self.assertEqual(audit.field_mismatches, ())
        self.assertEqual(audit.rehearsal_receipt_sha256,
                         audit.rederived_receipt_sha256)
        self.assertEqual(audit.sequence, 1)
        self.assertIsNone(audit.prev_audit_sha256)
        self.assertTrue(all(c["status"] == "passed"
                            for c in audit.checks))

    def test_audit_receipt_binds_and_honesty_named(self):
        body = _audit().as_dict()
        self.assertEqual(body["honesty"]["hash"],
                         "unkeyed_sha256_consistency_not_authenticity")
        self.assertFalse(body["real_census_written"])
        self.assertFalse(body["ceiling_raised"])
        self.assertFalse(body["honesty"]["blind_pin_possible"])
        unsigned = {k: v for k, v in body.items()
                    if k != "audit_sha256"}
        canonical = json.dumps(unsigned, sort_keys=True,
                               separators=(",", ":")).encode()
        self.assertEqual(body["audit_sha256"],
                         hashlib.sha256(canonical).hexdigest())
        self.assertIn("hash_honesty=unkeyed_sha256", render_audit(
            _audit()))

    def test_unrehashed_tamper_refused_by_receipt_hash(self):
        body = _receipt().as_dict()
        body["rehearsed_ceiling"] = 16
        audit = _audit(receipt=body)
        self.assertFalse(audit.ok)
        self.assertIn("receipt_hash_mismatch", audit.blockers)
        self.assertIn("audit_field_mismatch:rehearsed_ceiling",
                      audit.blockers)

    def test_rehashed_raise_forgery_still_refused(self):
        # A forger who recomputes receipt_sha256 gains nothing:
        # re-derivation disagrees and the raise is named.
        body = _receipt().as_dict()
        body["rehearsed_ceiling"] = 20
        audit = _audit(receipt=_rehash_receipt(body))
        self.assertNotIn("receipt_hash_mismatch", audit.blockers)
        self.assertIn("audit_field_mismatch:rehearsed_ceiling",
                      audit.blockers)
        self.assertIn("audit_pin_above_measured_residual",
                      audit.blockers)
        self.assertIn("audit_pin_above_baseline", audit.blockers)
        self.assertFalse(audit.ok)

    def test_rehashed_raise_above_current_ceiling_refused(self):
        census = _census_full("16")
        plan = _plan(census=census)
        body = _receipt(plan=plan, census=census).as_dict()
        body["rehearsed_ceiling"] = 17
        audit = _audit(plan=plan, receipt=_rehash_receipt(body),
                       census=census)
        self.assertIn("audit_ceiling_raise_refused", audit.blockers)

    def test_forged_ok_over_blocked_rehearsal_refused(self):
        # Receipt from a drifted census is honestly blocked; flip
        # ok and clear blockers, rehash — still forged.
        drifted = _census_full().replace('"unknown": 9',
                                         '"unknown": 8')
        body = _receipt(census=drifted).as_dict()
        self.assertFalse(body["ok"])
        body["ok"] = True
        body["blockers"] = []
        audit = _audit(receipt=_rehash_receipt(body), census=drifted)
        self.assertIn("forged_outcome_rederived_blocked",
                      audit.blockers)
        self.assertIn("audit_field_mismatch:ok", audit.blockers)
        self.assertFalse(audit.ok)

    def test_ok_inconsistent_with_own_blockers_refused(self):
        body = _receipt().as_dict()
        body["blockers"] = ["census_drift_since_plan"]
        audit = _audit(receipt=_rehash_receipt(body))
        self.assertIn("forged_outcome_ok_blockers_inconsistent",
                      audit.blockers)

    def test_faithfully_blocked_receipt_audits_clean(self):
        drifted = _census_full().replace('"unknown": 9',
                                         '"unknown": 8')
        receipt = _receipt(census=drifted)
        self.assertFalse(receipt.ok)
        audit = _audit(receipt=receipt, census=drifted)
        self.assertTrue(audit.ok, audit.blockers)

    def test_census_and_artifact_drift_since_rehearsal_named(self):
        audit = _audit(census=_census_full().replace(
            '"unknown": 9', '"unknown": 8'))
        self.assertIn("audit_census_drift_since_rehearsal",
                      audit.blockers)
        audit = _audit(text=_artifact(delegated_tools=5,
                                      delegated_params=9))
        self.assertIn("audit_artifact_drift_since_rehearsal",
                      audit.blockers)

    def test_receipt_bound_to_other_plan_refused(self):
        other_plan = _plan(census=_census_full("16"))
        audit = _audit(plan=other_plan, census=_census_full("16"))
        self.assertIn("receipt_plan_binding_mismatch",
                      audit.blockers)

    def test_stale_head_audit_refused(self):
        audit = _audit(current_head=OTHER_HEAD)
        self.assertIn("stale_head_audit_refused", audit.blockers)
        self.assertFalse(audit.ok)

    def test_smuggled_and_missing_fields_refused(self):
        body = _receipt().as_dict()
        body["second_outcome"] = "pinned_anyway"
        audit = _audit(receipt=_rehash_receipt(body))
        self.assertIn("receipt_unknown_field:second_outcome",
                      audit.blockers)
        body = _receipt().as_dict()
        del body["recount"]
        audit = _audit(receipt=_rehash_receipt(body))
        self.assertIn("receipt_missing_field:recount",
                      audit.blockers)

    def test_strict_types_bool_is_not_a_count(self):
        body = _receipt().as_dict()
        body["measured_tools"] = True
        audit = _audit(receipt=_rehash_receipt(body))
        self.assertIn("receipt_field_type_invalid:measured_tools",
                      audit.blockers)
        body = _receipt().as_dict()
        body["ok"] = 1
        audit = _audit(receipt=_rehash_receipt(body))
        self.assertIn("receipt_field_type_invalid:ok", audit.blockers)

    def test_invented_blocker_vocabulary_refused(self):
        body = _receipt().as_dict()
        body["ok"] = False
        body["blockers"] = ["Forged Blocker!"]
        audit = _audit(receipt=_rehash_receipt(body))
        self.assertTrue(any(b.startswith("unknown_rehearsal_blocker:")
                            for b in audit.blockers), audit.blockers)
        # An invented snake_case blocker passes shape but cannot
        # survive re-derivation.
        body["blockers"] = ["invented_refusal_reason"]
        audit = _audit(receipt=_rehash_receipt(body))
        self.assertIn("audit_field_mismatch:blockers", audit.blockers)

    def test_duplicate_blockers_refused(self):
        body = _receipt().as_dict()
        body["ok"] = False
        body["blockers"] = ["census_drift_since_plan"] * 2
        audit = _audit(receipt=_rehash_receipt(body))
        self.assertIn("duplicate_rehearsal_blockers", audit.blockers)

    def test_steps_tamper_refused(self):
        body = _receipt().as_dict()
        body["steps"] = list(reversed(body["steps"]))
        audit = _audit(receipt=_rehash_receipt(body))
        self.assertTrue(any(b.startswith("receipt_steps_malformed:")
                            for b in audit.blockers), audit.blockers)
        body = _receipt().as_dict()
        for step in body["steps"]:
            step["status"] = "blocked"
        audit = _audit(receipt=_rehash_receipt(body))
        self.assertIn("steps_status_inconsistent_with_outcome",
                      audit.blockers)

    def test_softened_recount_and_fresh_expectations_refused(self):
        body = _receipt().as_dict()
        body["recount"]["other_pins_unchanged"] = False
        audit = _audit(receipt=_rehash_receipt(body))
        self.assertIn("audit_field_mismatch:recount", audit.blockers)
        body = _receipt().as_dict()
        body["fresh_measurement"]["expected_ceiling"] = 16
        audit = _audit(receipt=_rehash_receipt(body))
        self.assertIn("audit_field_mismatch:fresh_measurement",
                      audit.blockers)

    def test_safety_claim_lies_refused(self):
        body = _receipt().as_dict()
        body["real_census_written"] = True
        audit = _audit(receipt=_rehash_receipt(body))
        self.assertIn("real_census_written_claim_refused",
                      audit.blockers)
        body = _receipt().as_dict()
        body["rollback_census_sha256"] = "0" * 64
        audit = _audit(receipt=_rehash_receipt(body))
        self.assertIn("rollback_claim_inconsistent", audit.blockers)
        body = _receipt().as_dict()
        body["rollback_byte_identical"] = False
        audit = _audit(receipt=_rehash_receipt(body))
        self.assertIn("ok_without_byte_identical_rollback",
                      audit.blockers)
        body = _receipt().as_dict()
        body["temp_copy_used"] = False
        audit = _audit(receipt=_rehash_receipt(body))
        self.assertIn("ok_without_temp_copy_proof", audit.blockers)

    def test_missing_and_malformed_receipt_refused(self):
        audit = audit_ceiling_pin_rehearsal(
            _plan(), None, census_source=_census_full(),
            artifact_text=_artifact(), current_head=HEAD)
        self.assertIn("receipt_missing", audit.blockers)
        audit = _audit(receipt="pinned, trust me")
        self.assertIn("receipt_not_a_dict", audit.blockers)
        audit = audit_ceiling_pin_rehearsal(
            None, _receipt(), census_source=_census_full(),
            artifact_text=_artifact(), current_head=HEAD)
        self.assertIn("plan_missing_for_audit", audit.blockers)

    def test_noop_receipt_audits_clean(self):
        census = _census_full("4")
        plan = _plan(census=census)
        receipt = _receipt(plan=plan, census=census)
        self.assertEqual(receipt.action, "noop_already_pinned")
        audit = _audit(plan=plan, receipt=receipt, census=census)
        self.assertTrue(audit.ok, audit.blockers)

    def test_chain_extends_with_linkage_and_sequence(self):
        first = _audit().as_dict()
        # Second audit: a different (blocked) receipt, same plan.
        drifted = _census_full().replace('"unknown": 9',
                                         '"unknown": 8')
        second = _audit(receipt=_receipt(census=drifted),
                        census=drifted, prior_chain=[first])
        self.assertTrue(second.ok, second.blockers)
        self.assertEqual(second.sequence, 2)
        self.assertEqual(second.prev_audit_sha256,
                         first["audit_sha256"])
        verdict = verify_audit_chain([first, second.as_dict()])
        self.assertTrue(verdict.ok, verdict.blockers)
        self.assertEqual(verdict.length, 2)

    def test_chain_replay_of_same_receipt_refused(self):
        first = _audit().as_dict()
        audit = _audit(prior_chain=[first])
        self.assertIn("audit_replay_of_receipt_refused",
                      audit.blockers)
        verdict = verify_audit_chain([first, first])
        self.assertFalse(verdict.ok)

    def test_broken_chain_refuses_extension(self):
        first = _audit().as_dict()
        first["sequence"] = 7  # un-rehashed break
        audit = _audit(prior_chain=[first])
        self.assertIn("audit_chain_sequence_broken", audit.blockers)
        self.assertIn("audit_chain_hash_mismatch", audit.blockers)
        self.assertFalse(audit.ok)

    def test_rehashed_chain_linkage_break_refused(self):
        first = _audit().as_dict()
        drifted = _census_full().replace('"unknown": 9',
                                         '"unknown": 8')
        second = _audit(receipt=_receipt(census=drifted),
                        census=drifted,
                        prior_chain=[first]).as_dict()
        second["prev_audit_sha256"] = "0" * 64
        verdict = verify_audit_chain(
            [first, _rehash_audit(second)])
        self.assertIn("audit_chain_broken_linkage", verdict.blockers)

    def test_chain_bound_to_other_plan_refused(self):
        first = _audit().as_dict()
        census = _census_full("16")
        plan = _plan(census=census)
        audit = _audit(plan=plan,
                       receipt=_receipt(plan=plan, census=census),
                       census=census, prior_chain=[first])
        self.assertIn("audit_chain_plan_mismatch", audit.blockers)

    def test_chain_shape_closed(self):
        verdict = verify_audit_chain("not-a-chain")
        self.assertEqual(verdict.blockers,
                         ("audit_chain_not_a_list",))
        verdict = verify_audit_chain([{"ok": True}])
        self.assertIn("audit_chain_entry_missing_fields",
                      verdict.blockers)
        entry = _audit().as_dict()
        entry["smuggled"] = True
        verdict = verify_audit_chain([_rehash_audit(entry)])
        self.assertIn("audit_chain_entry_unknown_fields",
                      verdict.blockers)
        self.assertTrue(verify_audit_chain([]).ok)

    def test_blocked_audit_is_recorded_in_chain(self):
        body = _receipt().as_dict()
        body["rehearsed_ceiling"] = 20
        blocked = _audit(receipt=_rehash_receipt(body))
        self.assertFalse(blocked.ok)
        verdict = verify_audit_chain([blocked.as_dict()])
        self.assertTrue(verdict.ok, verdict.blockers)

    def test_every_emitted_blocker_is_known_vocabulary(self):
        body = _receipt().as_dict()
        body["rehearsed_ceiling"] = 20
        body["extra"] = 1
        for audit in (_audit(), _audit(receipt=_rehash_receipt(body)),
                      _audit(current_head=OTHER_HEAD),
                      audit_ceiling_pin_rehearsal(
                          None, None, census_source=None,
                          artifact_text=None)):
            for blocker in audit.blockers:
                self.assertTrue(is_known_audit_blocker(blocker),
                                blocker)
        self.assertTrue(AUDIT_BLOCKERS)

    def test_checks_name_their_own_blockers(self):
        body = _receipt().as_dict()
        body["rehearsed_ceiling"] = 20
        audit = _audit(receipt=_rehash_receipt(body))
        by_id = {c["id"]: c for c in audit.checks}
        self.assertEqual(
            by_id["rederived_rehearsal_match"]["status"], "blocked")
        self.assertEqual(by_id["safety_claims"]["status"], "blocked")
        self.assertEqual(by_id["freshness_head"]["status"], "passed")
        self.assertEqual(by_id["chain_linkage"]["status"], "passed")

    def test_cli_audit_and_chain_verify_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = {}
            for name, content in (
                    ("artifact.txt", _artifact()),
                    ("census.py", _census_full()),
                    ("plan.json", json.dumps(_plan().as_dict())),
                    ("receipt.json",
                     json.dumps(_receipt().as_dict()))):
                paths[name] = os.path.join(tmp, name)
                with open(paths[name], "w", encoding="utf-8") as fh:
                    fh.write(content)
            census_before = open(paths["census.py"], "rb").read()
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main([paths["artifact.txt"],
                             "--census", paths["census.py"],
                             "--plan-json", paths["plan.json"],
                             "--receipt-json", paths["receipt.json"],
                             "--current-head", HEAD])
            self.assertEqual(code, 0, out.getvalue())
            self.assertIn("ceiling_pin_audit_ok=true", out.getvalue())
            self.assertEqual(open(paths["census.py"], "rb").read(),
                             census_before)
            chain_path = os.path.join(tmp, "chain.json")
            with open(chain_path, "w", encoding="utf-8") as fh:
                json.dump([_audit().as_dict()], fh)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(["--verify-chain-json", chain_path])
            self.assertEqual(code, 0, out.getvalue())
            self.assertIn("audit_chain_ok=true", out.getvalue())
            # Tampered receipt file exits 2.
            body = _receipt().as_dict()
            body["ok"] = False
            with open(paths["receipt.json"], "w",
                      encoding="utf-8") as fh:
                json.dump(body, fh)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main([paths["artifact.txt"],
                             "--census", paths["census.py"],
                             "--plan-json", paths["plan.json"],
                             "--receipt-json", paths["receipt.json"],
                             "--current-head", HEAD])
            self.assertEqual(code, 2)
            self.assertIn("blocker=", out.getvalue())

    def test_cli_has_no_apply_or_write_flag(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                main(["--apply"])
            with self.assertRaises(SystemExit):
                main(["--write-census"])

    def test_real_census_ceiling_still_unpinned_and_baseline(self):
        # Gate wiring honesty: this lane audits; it does not pin.
        from tests.registry_census import SCHEMA_HANDLER_CEILING
        self.assertIsNone(
            SCHEMA_HANDLER_CEILING["undeclared_delegated"])
        self.assertEqual(SCHEMA_DELEGATED_BASELINE_TOOLS, 16)
        self.assertEqual(TOOL_CENSUS, 1187)


if __name__ == "__main__":
    unittest.main()
