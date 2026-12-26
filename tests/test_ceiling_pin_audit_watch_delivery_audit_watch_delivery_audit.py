"""Ceiling-pin audit watch delivery audit watch delivery audit.

Stacked on PR #180's delivery seam. These tests prove the
audit recomputes spec/receipt/payload/dedupe/delivery-id and
masked-recipient hashes, enforces the recipient-hash
allowlist, names ack/nack/partial/retry/dead-letter
completeness from a closed vocabulary, catches dedupe/
cooldown violations and fixture-as-live and ack-as-fixed as
critical, refuses secret-shaped input without echo, mints a
hash receipt that verify re-derives, and never sends, plans,
writes the census, or raises a ceiling — CLI verify-only, no
--send flag, census 1187, ceiling None, baseline 16/171,
docs over 10KB.
"""

from __future__ import annotations

import contextlib
import copy
import hashlib
import io
import json
import os
import tempfile
import unittest

from nomorals.tools.ceiling_pin_audit_watch_delivery_audit_watch_delivery import (
    attempt_delivery,
    plan_delivery,
)
from nomorals.tools.ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit import (
    AUDIT_FINDINGS,
    audit_delivery_chain,
    finding_severity,
    is_known_audit_finding,
    main,
    render_audit_result,
    verify_delivery_audit_receipt,
)
from tests.test_ceiling_pin_audit_watch_delivery_audit_watch_delivery import (
    NOW,
    RECIPIENT,
    RECIPIENT_SHA,
    _watch_receipt,
    _plan,
    _reseal,
    _spec,
)


def _codes(result):
    return {f["code"] for f in result.findings}


def _acked_chain(spec=None, watch=None, mode="live",
                 channel="chat", recipient=RECIPIENT):
    spec = spec or _spec()
    watch = watch or _watch_receipt()
    plan = plan_delivery(spec, watch, channel,
                         recipient_ref=recipient, now=NOW,
                         mode=mode)
    assert plan.ok, plan.blockers
    att = attempt_delivery(
        spec, watch, plan.chain,
        sender=lambda envelope: {
            "status": "acked", "proof": "received",
            "ack_ref": "ack-ref-1"},
        authorize=True, now=NOW + 10)
    assert att.outcome == "acked", att.as_dict()
    return spec, watch, list(att.chain)


def _failed_chain(spec=None, watch=None, retryable=True,
                  max_attempts=3):
    spec = spec or _spec(max_attempts=max_attempts,
                         backoff_seconds=[60, 300, 900])
    watch = watch or _watch_receipt()
    plan = _plan(spec=spec, receipt=watch)
    att = attempt_delivery(
        spec, watch, plan.chain,
        sender=lambda envelope: {
            "status": "failed",
            "error_kind": "channel_unavailable",
            "retryable": retryable},
        authorize=True, now=NOW + 10)
    return spec, watch, att


class CleanAndReceiptTests(unittest.TestCase):
    def test_clean_acked_chain_audits_clean(self):
        spec, watch, chain = _acked_chain()
        result = audit_delivery_chain(spec, chain, watch,
                                      as_of=NOW + 20)
        self.assertTrue(result.ok)
        self.assertTrue(result.valid, result.findings)
        self.assertEqual(result.verdict, "clean")
        self.assertEqual(result.findings, ())
        self.assertEqual(result.counts["live_acked"], 1)
        self.assertEqual(result.counts["fixture_acked"], 0)
        self.assertFalse(result.receipt["honesty"]
                         ["ack_means_fixed"])
        self.assertFalse(result.receipt["honesty"]
                         ["built_in_send"])

    def test_receipt_verify_rederives_and_binds(self):
        spec, watch, chain = _acked_chain()
        result = audit_delivery_chain(spec, chain, watch,
                                      as_of=NOW + 20)
        verdict = verify_delivery_audit_receipt(
            result.receipt, spec, chain, watch)
        self.assertTrue(verdict.ok, verdict.blockers)
        # rehashed clean claim over a tampered chain refuses
        forged = copy.deepcopy(result.receipt)
        forged["verdict"] = "clean"
        body = {k: v for k, v in forged.items()
                if k != "receipt_sha256"}
        forged["receipt_sha256"] = hashlib.sha256(json.dumps(
            body, sort_keys=True,
            separators=(",", ":")).encode()).hexdigest()
        dirty = copy.deepcopy(chain)
        dirty[-1]["state"] = "dead_letter"
        verdict = verify_delivery_audit_receipt(
            forged, spec, dirty, watch)
        self.assertFalse(verdict.ok)
        self.assertTrue(any(
            b.startswith("audit_receipt_mismatch:")
            for b in verdict.blockers), verdict.blockers)

    def test_prior_audit_receipt_binding_checked(self):
        spec, watch, chain = _acked_chain()
        first = audit_delivery_chain(spec, chain, watch,
                                     as_of=NOW + 20)
        second = audit_delivery_chain(
            spec, chain, watch, as_of=NOW + 20,
            prior_audit_receipt=first.receipt)
        self.assertEqual(second.verdict, "clean")
        tampered = copy.deepcopy(first.receipt)
        tampered["verdict"] = "attention"
        third = audit_delivery_chain(
            spec, chain, watch, as_of=NOW + 20,
            prior_audit_receipt=tampered)
        self.assertIn("audit_receipt_hash_mismatch",
                      _codes(third))
        self.assertEqual(third.verdict, "invalid")

    def test_finding_vocabulary_is_closed(self):
        self.assertEqual(len(AUDIT_FINDINGS),
                         len(set(AUDIT_FINDINGS)))
        for code in AUDIT_FINDINGS:
            self.assertTrue(is_known_audit_finding(code))
            self.assertIn(finding_severity(code),
                          ("critical", "major", "info"))
        self.assertEqual(finding_severity("fixture_as_live"),
                         "critical")
        self.assertFalse(is_known_audit_finding("made_up"))


class HashRecomputationTests(unittest.TestCase):
    def test_tampered_receipt_hash_is_critical(self):
        spec, watch, chain = _acked_chain()
        chain[-1]["attempt"] = 2
        result = audit_delivery_chain(spec, chain, watch)
        self.assertIn("receipt_hash_mismatch", _codes(result))
        self.assertEqual(result.verdict, "invalid")
        self.assertFalse(result.valid)

    def test_rehashed_payload_forgery_named(self):
        spec, watch, chain = _acked_chain()
        forged = copy.deepcopy(chain)
        forged[-1]["payload"]["outcome"] = "alert"
        forged[-1]["underlying_outcome"] = "alert"
        forged[-1] = _reseal(forged[-1])
        result = audit_delivery_chain(spec, forged, watch)
        self.assertIn("payload_hash_mismatch", _codes(result))
        self.assertIn("payload_watch_mismatch", _codes(result))

    def test_rehashed_dedupe_and_id_forgery_named(self):
        spec, watch, chain = _acked_chain()
        forged = copy.deepcopy(chain)
        forged[0]["dedupe_key"] = "0" * 64
        forged[0] = _reseal(forged[0])
        result = audit_delivery_chain(spec, forged, watch)
        self.assertIn("dedupe_key_mismatch", _codes(result))
        self.assertIn("delivery_id_mismatch", _codes(result))

    def test_spec_tamper_and_chain_linkage_named(self):
        spec, watch, chain = _acked_chain()
        bad_spec = copy.deepcopy(spec)
        bad_spec["cooldown_seconds"] = 1
        result = audit_delivery_chain(bad_spec, chain, watch)
        self.assertIn("spec_hash_mismatch", _codes(result))
        broken = copy.deepcopy(chain)
        broken[1]["prev_receipt_sha256"] = "f" * 64
        broken[1] = _reseal(broken[1])
        result = audit_delivery_chain(spec, broken, watch)
        self.assertIn("chain_broken_linkage", _codes(result))

    def test_empty_and_non_list_chain_named(self):
        spec = _spec()
        result = audit_delivery_chain(spec, [])
        self.assertIn("chain_empty", _codes(result))
        self.assertFalse(result.valid)
        result = audit_delivery_chain(spec, "nope")
        self.assertIn("chain_not_a_list", _codes(result))


class CompletenessTests(unittest.TestCase):
    def test_planned_and_attempted_unresolved_named(self):
        spec, watch = _spec(), _watch_receipt()
        plan = _plan(spec=spec, receipt=watch)
        result = audit_delivery_chain(
            spec, list(plan.chain), watch)
        self.assertIn("planned_unattempted", _codes(result))
        self.assertEqual(result.verdict, "attention")
        chain = list(plan.chain)
        attempted = copy.deepcopy(chain[-1])
        attempted.update({
            "state": "attempted",
            "disposition": "attempt_in_flight", "attempt": 1,
            "sequence": 2,
            "prev_receipt_sha256": chain[-1]["receipt_sha256"],
            "recorded_at": NOW + 5})
        chain.append(_reseal(attempted))
        result = audit_delivery_chain(spec, chain, watch)
        self.assertIn("attempt_in_flight_unresolved",
                      _codes(result))

    def test_retry_pending_then_overdue(self):
        spec, watch, att = _failed_chain()
        self.assertEqual(att.outcome, "failed")
        pending = audit_delivery_chain(
            spec, list(att.chain), watch, as_of=NOW + 20)
        self.assertIn("retry_pending_named", _codes(pending))
        self.assertTrue(pending.valid, pending.findings)
        overdue = audit_delivery_chain(
            spec, list(att.chain), watch, as_of=NOW + 3600)
        self.assertIn("retry_overdue_unattempted",
                      _codes(overdue))
        self.assertFalse(overdue.valid)
        self.assertEqual(overdue.counts["retry_overdue"], 1)

    def test_dead_letter_unresolved_major(self):
        spec, watch, att = _failed_chain(retryable=False)
        self.assertEqual(att.outcome, "dead_letter")
        result = audit_delivery_chain(
            spec, list(att.chain), watch, as_of=NOW + 20)
        self.assertIn("dead_letter_unresolved", _codes(result))
        self.assertEqual(result.verdict, "attention")
        self.assertEqual(result.counts["dead_letter"], 1)

    def test_partial_delivery_never_rounded_up(self):
        spec, watch, chain = _acked_chain(
            spec=_spec(channels=("chat", "email")))
        plan2 = plan_delivery(
            spec, watch, "email", recipient_ref=RECIPIENT,
            now=NOW + 30, previous_receipts=chain)
        self.assertTrue(plan2.ok, plan2.blockers)
        att2 = attempt_delivery(
            spec, watch, plan2.chain,
            sender=lambda envelope: {
                "status": "failed",
                "error_kind": "recipient_unreachable",
                "retryable": False},
            authorize=True, now=NOW + 40)
        result = audit_delivery_chain(
            spec, list(att2.chain), watch, as_of=NOW + 50)
        self.assertIn("partial_delivery_unresolved",
                      _codes(result))
        self.assertEqual(result.counts["partial_groups"], 1)
        self.assertEqual(result.counts["live_acked"], 1)

    def test_acked_without_ack_ref_is_info_not_live_proof(self):
        spec, watch = _spec(), _watch_receipt()
        plan = _plan(spec=spec, receipt=watch)
        att = attempt_delivery(
            spec, watch, plan.chain,
            sender=lambda envelope: {"status": "acked"},
            authorize=True, now=NOW + 10)
        result = audit_delivery_chain(
            spec, list(att.chain), watch, as_of=NOW + 20)
        self.assertIn("acked_without_ack_ref", _codes(result))
        self.assertTrue(result.valid, result.findings)


class DedupeCooldownFixtureTests(unittest.TestCase):
    def test_suppressed_duplicate_named_info(self):
        spec, watch, chain = _acked_chain()
        again = plan_delivery(
            spec, watch, "chat", recipient_ref=RECIPIENT,
            now=NOW + 7200, previous_receipts=chain)
        self.assertEqual(again.outcome, "suppressed")
        result = audit_delivery_chain(
            spec, list(again.chain), watch, as_of=NOW + 7300)
        self.assertIn("suppressed_named", _codes(result))
        self.assertTrue(result.valid, result.findings)

    def test_rehashed_redelivery_after_ack_critical(self):
        spec, watch, chain = _acked_chain()
        forged = copy.deepcopy(chain)
        replay = copy.deepcopy(chain[0])
        replay.update({
            "sequence": len(chain) + 1,
            "prev_receipt_sha256": chain[-1]["receipt_sha256"],
            "planned_at": NOW + 7200,
            "recorded_at": NOW + 7200})
        replay["delivery_id"] = hashlib.sha256(json.dumps({
            "dedupe_key": replay["dedupe_key"],
            "planned_at": NOW + 7200,
            "prev_receipt_sha256": chain[-1]["receipt_sha256"]},
            sort_keys=True,
            separators=(",", ":")).encode()).hexdigest()
        forged.append(_reseal(replay))
        result = audit_delivery_chain(
            spec, forged, watch, as_of=NOW + 7300)
        self.assertIn("duplicate_acked_redelivery",
                      _codes(result))
        self.assertEqual(result.verdict, "invalid")

    def test_fixture_ack_named_never_live(self):
        spec, watch, chain = _acked_chain(mode="fixture")
        result = audit_delivery_chain(spec, chain, watch,
                                      as_of=NOW + 20)
        self.assertIn("fixture_delivery_named", _codes(result))
        self.assertEqual(result.counts["fixture_acked"], 1)
        self.assertEqual(result.counts["live_acked"], 0)
        self.assertTrue(result.valid, result.findings)
        self.assertIn("fixture_never_live=true",
                      render_audit_result(result))

    def test_fixture_claimed_live_is_critical(self):
        spec, watch, chain = _acked_chain(mode="fixture")
        forged = copy.deepcopy(chain)
        forged[-1]["live"] = True
        forged[-1]["proof_level"] = "received"
        forged[-1] = _reseal(forged[-1])
        result = audit_delivery_chain(spec, forged, watch)
        self.assertIn("fixture_as_live", _codes(result))
        self.assertEqual(result.verdict, "invalid")

    def test_ack_claimed_fixed_is_critical(self):
        spec, watch, chain = _acked_chain()
        forged = copy.deepcopy(chain)
        forged[-1]["ack_means_fixed"] = True
        forged[-1] = _reseal(forged[-1])
        result = audit_delivery_chain(spec, forged, watch)
        self.assertIn("ack_claimed_fixed", _codes(result))
        self.assertEqual(result.verdict, "invalid")


class SecretAndCliTests(unittest.TestCase):
    def test_secret_refused_without_echo(self):
        spec, watch, chain = _acked_chain()
        poisoned = copy.deepcopy(chain)
        poisoned[0]["payload"]["events"][0]["event"] = \
            "token=" + "supersecretvalue123"
        result = audit_delivery_chain(spec, poisoned, watch)
        self.assertFalse(result.ok)
        self.assertEqual(result.verdict, "blocked")
        for surface in (json.dumps(result.as_dict()),
                        render_audit_result(result)):
            self.assertNotIn("supersecretvalue123", surface)

    def test_cli_verify_only(self):
        spec, watch, chain = _acked_chain()
        with tempfile.TemporaryDirectory() as tmp:
            paths = {}
            for name, payload in (("spec", spec),
                                  ("chain", chain),
                                  ("watch", watch)):
                path = os.path.join(tmp, name + ".json")
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump(payload, fh)
                paths[name] = path
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main([
                    "--spec-json", paths["spec"],
                    "--chain-json", paths["chain"],
                    "--watch-receipt-json", paths["watch"],
                    "--as-of", str(NOW + 20)])
            self.assertEqual(code, 0, out.getvalue())
            self.assertIn("verdict=clean", out.getvalue())
            self.assertIn("ack_means_fixed=false",
                          out.getvalue())
            with self.assertRaises(SystemExit):
                with contextlib.redirect_stderr(io.StringIO()):
                    main(["--spec-json", paths["spec"],
                          "--chain-json", paths["chain"],
                          "--send"])

    def test_docs_and_gate_wiring(self):
        import pathlib
        docs = pathlib.Path(
            "docs/CEILING_PIN_AUDIT_WATCH_DELIVERY_AUDIT_"
            "WATCH_DELIVERY_AUDIT.md"
        ).read_bytes()
        self.assertGreater(len(docs), 10_000)
        self.assertIn(b"CI-unproven", docs)
        self.assertIn(b"1187", docs)
        for workflow in (".github/workflows/measurement.yml",
                         ".github/workflows/"
                         "shared-measurement.yml"):
            text = pathlib.Path(workflow).read_text()
            self.assertIn(
                "test_ceiling_pin_audit_watch_delivery_"
                "audit_watch_delivery_audit.py", text)


class RecipientAllowlistMaskTests(unittest.TestCase):
    def test_masked_mismatch_and_allowlist_breach(self):
        spec = _spec(allowed_recipient_ref_sha256s=[
            RECIPIENT_SHA])
        spec2, watch, chain = _acked_chain(spec=spec)
        result = audit_delivery_chain(spec, chain, watch,
                                      as_of=NOW + 20)
        self.assertEqual(result.verdict, "clean",
                         result.findings)
        forged = copy.deepcopy(chain)
        forged[-1]["recipient_masked"] = "sha256:deadbeef…0000"
        forged[-1] = _reseal(forged[-1])
        result = audit_delivery_chain(spec, forged, watch)
        self.assertIn("recipient_masked_mismatch",
                      _codes(result))
        other = _spec(allowed_recipient_ref_sha256s=["0" * 64])
        # chain bound to first spec: audit under other spec
        # names spec mismatch; reseal spec binding to isolate
        # the allowlist breach
        forged = copy.deepcopy(chain)
        for body in forged:
            body["spec_sha256"] = other["spec_sha256"]
        forged = [_reseal(b) for b in forged]
        # linkage hashes changed; allowlist code must appear
        result = audit_delivery_chain(other, forged, watch)
        self.assertIn("recipient_not_allowlisted",
                      _codes(result))
        self.assertEqual(
            finding_severity("recipient_not_allowlisted"),
            "critical")
        self.assertNotIn(RECIPIENT,
                         json.dumps(result.as_dict()))

    def test_underlying_fixture_as_live_named_not_laundered(self):
        spec, watch, chain = _acked_chain()
        forged = copy.deepcopy(chain)
        for body in forged:
            body["payload"]["fixture_as_live_named"] = True
            body["payload_sha256"] = hashlib.sha256(
                json.dumps(body["payload"], sort_keys=True,
                           separators=(",", ":")
                           ).encode()).hexdigest()
        forged = [_reseal(b) for b in forged]
        result = audit_delivery_chain(spec, forged, None)
        self.assertIn("underlying_fixture_as_live_named",
                      _codes(result))
        self.assertGreaterEqual(
            result.counts["underlying_fixture_as_live"], 1)
        self.assertEqual(
            finding_severity(
                "underlying_fixture_as_live_named"), "info")


if __name__ == "__main__":
    unittest.main()
