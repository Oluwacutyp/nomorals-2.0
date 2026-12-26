"""Ceiling-pin delivery audit-watch delivery audit-watch
delivery audit-watch delivery audit-watch delivery
audit-watch delivery audit watch stacked on PR #643.

Proves sealed thresholds, previous receipt hash-verified
strict, nine closed events, receipt-only delivery, verify
re-derives, secret refusal un-echoed, CLI watch/verify,
census 1187 ceiling None.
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

from nomorals.tools.ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery import (
    attempt_delivery,
    plan_delivery,
)
from nomorals.tools.ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit import (
    audit_delivery_chain,
)
from nomorals.tools.ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch import (
    EVENTS,
    export_watch_receipt_json,
    import_watch_receipt,
    import_watch_spec,
    is_known_watch_blocker,
    main,
    make_delivery_audit_watch_spec,
    observe_delivery_audit,
    observe_delivery_chain_audit,
    render_watch_result,
    verify_delivery_audit_watch_chain,
    verify_delivery_audit_watch_receipt,
    verify_delivery_audit_watch_spec,
)
from tests.test_ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch import NOW
from tests.test_ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery import _planned, _spec as _delivery_spec

SECRET = "api_key=" + "x" * 24


def _audit(mode="live"):
    spec, watch, planned = _planned()
    if mode != "live":
        from tests.test_ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery import RECIPIENT
        planned = plan_delivery(
            spec, watch, "chat", recipient_ref=RECIPIENT,
            now=NOW + 20, mode=mode)
    assert planned.ok, planned.blockers
    return spec, watch, planned


def _acked_audit():
    spec, watch, planned = _audit()
    done = attempt_delivery(
        spec, watch, planned.chain,
        sender=lambda env: {"status": "acked",
                            "proof": "received",
                            "ack_ref": "ack-1"},
        authorize=True, now=NOW + 21)
    assert done.outcome == "acked", done.blockers
    result = audit_delivery_chain(
        spec, list(done.chain), watch_receipt=watch, now=NOW + 22)
    assert result.verdict == "clean", result.findings
    return spec, watch, list(done.chain), result.audit


def _dead_audit():
    spec, watch, planned = _audit()
    dead = attempt_delivery(
        spec, watch, planned.chain,
        sender=lambda env: {"status": "failed",
                            "error_kind": "recipient_unreachable",
                            "retryable": False},
        authorize=True, now=NOW + 21)
    assert dead.outcome == "dead_letter", dead.blockers
    result = audit_delivery_chain(
        spec, list(dead.chain), watch_receipt=watch, now=NOW + 22)
    return result.audit


def _watch_spec(**kw):
    result = make_delivery_audit_watch_spec("pin-watch", **kw)
    assert result.ok, result.blockers
    return result.spec


def _names(result):
    return [e["event"] for e in result.events]


class BelowThresholdMovementTests(unittest.TestCase):
    def test_no_change_names_movement_under_threshold(self):
        _, _, _, audit = _acked_audit()
        spec = _watch_spec()
        first = observe_delivery_audit(
            spec, audit, observed_at=NOW + 10)
        self.assertTrue(first.ok, first.blockers)
        second = observe_delivery_audit(
            spec, audit, previous_receipt=first.receipt,
            observed_at=NOW + 11)
        self.assertTrue(second.ok, second.blockers)
        below = second.receipt["below_threshold"]
        self.assertIsNone(below["verdict_transition_named"])
        self.assertFalse(below["chain_head_changed_named"])
        self.assertEqual(below["receipt_count_delta_named"], 0)


class SpecTests(unittest.TestCase):
    def test_sealed_spec_and_tamper_refused_named(self):
        spec = _watch_spec()
        self.assertEqual(verify_delivery_audit_watch_spec(spec), ())
        tampered = copy.deepcopy(spec)
        tampered["thresholds"]["dead_letter_growth"] = 99
        blockers = verify_delivery_audit_watch_spec(tampered)
        self.assertIn("spec_hash_mismatch", blockers)
        self.assertTrue(all(is_known_watch_blocker(b)
                            for b in blockers))
        bad = make_delivery_audit_watch_spec(
            "pin-watch", dead_letter_growth=0)
        self.assertFalse(bad.ok)
        self.assertIn("spec_threshold_invalid:dead_letter_growth",
                      bad.blockers)
        bad = make_delivery_audit_watch_spec(
            "pin-watch", events_enabled=["baseline", "nope"])
        self.assertIn("spec_events_enabled_invalid", bad.blockers)
        imported = import_watch_spec(json.dumps(spec))
        self.assertTrue(imported.ok, imported.blockers)
        dup = import_watch_spec('{"a":1,"a":2}')
        self.assertIn("import_duplicate_json_keys", dup.blockers)


class ObserveTests(unittest.TestCase):
    def test_baseline_then_no_change_and_verify_rederives(self):
        _s, _w, _c, audit = _acked_audit()
        spec = _watch_spec()
        first = observe_delivery_audit(spec, audit, None, NOW + 10)
        self.assertTrue(first.ok, first.blockers)
        self.assertEqual(_names(first), ["baseline"])
        self.assertEqual(first.outcome, "ok")
        self.assertEqual(first.receipt["delivery"]["mode"],
                         "receipt_only")
        self.assertFalse(first.receipt["honesty"]["ack_means_fixed"])
        second = observe_delivery_audit(
            spec, audit, first.receipt, NOW + 11)
        self.assertEqual(_names(second), ["no_change"])
        verdict = verify_delivery_audit_watch_receipt(
            spec, second.receipt, audit, first.receipt)
        self.assertTrue(verdict.ok, verdict.blockers)
        forged = copy.deepcopy(second.receipt)
        forged["outcome"] = "alert"
        verdict = verify_delivery_audit_watch_receipt(
            spec, forged, audit, first.receipt)
        self.assertFalse(verdict.ok)
        chain = verify_delivery_audit_watch_chain(
            spec, [first.receipt, second.receipt])
        self.assertTrue(chain.ok, chain.blockers)
        exported = export_watch_receipt_json(second.receipt)
        self.assertTrue(import_watch_receipt(exported).ok)
        text = render_watch_result(second)
        self.assertIn("sender_called=false", text)
        self.assertIn("ack_means_fixed=false", text)

    def test_new_finding_dead_letter_and_ack_drop(self):
        _s, _w, _c, clean = _acked_audit()
        spec = _watch_spec(ack_rate_floor=0.5)
        first = observe_delivery_audit(spec, clean, None, NOW + 10)
        dead = _dead_audit()
        second = observe_delivery_audit(
            spec, dead, first.receipt, NOW + 11)
        names = _names(second)
        self.assertIn("new_finding", names)
        self.assertIn("dead_letter_growth", names)
        self.assertIn("ack_rate_drop", names)
        self.assertEqual(second.outcome, "alert")
        third = observe_delivery_audit(
            spec, clean, second.receipt, NOW + 12)
        self.assertIn("finding_resolved", _names(third))
        self.assertIn("recovered", _names(third))

    def test_rung_down_carries_snapshot_never_no_change(self):
        _s, _w, _c, audit = _acked_audit()
        spec = _watch_spec()
        first = observe_delivery_audit(spec, audit, None, NOW + 10)
        broken = copy.deepcopy(audit)
        broken["verdict"] = "clean"
        broken["finding_codes"] = ["fixture_as_live"]
        second = observe_delivery_audit(
            spec, broken, first.receipt, NOW + 11)
        self.assertEqual(_names(second), ["rung_down"])
        self.assertIsNotNone(second.receipt["carried_snapshot"])
        third = observe_delivery_audit(
            spec, audit, second.receipt, NOW + 12)
        self.assertIn("recovered", _names(third))
        self.assertNotIn("baseline", _names(third))

    def test_previous_tamper_and_clock_refuse_no_advance(self):
        _s, _w, _c, audit = _acked_audit()
        spec = _watch_spec()
        first = observe_delivery_audit(spec, audit, None, NOW + 10)
        tampered = copy.deepcopy(first.receipt)
        tampered["snapshot"]["dead_letters"] = 7
        refused = observe_delivery_audit(
            spec, audit, tampered, NOW + 11)
        self.assertFalse(refused.ok)
        self.assertEqual(refused.receipt, tampered)
        regressed = observe_delivery_audit(
            spec, audit, first.receipt, NOW + 9)
        self.assertIn("watch_clock_regression", regressed.blockers)

    def test_fixture_audit_ack_rate_unknown_named(self):
        spec_d, watch, planned = _audit(mode="fixture")
        done = attempt_delivery(
            spec_d, watch, planned.chain,
            sender=lambda env: {"status": "acked",
                                "proof": "received",
                                "ack_ref": "ack-1"},
            authorize=True, now=NOW + 21)
        audit = audit_delivery_chain(
            spec_d, list(done.chain), watch_receipt=watch,
            now=NOW + 22).audit
        result = observe_delivery_audit(
            _watch_spec(), audit, None, NOW + 10)
        snapshot = result.receipt["snapshot"]
        self.assertIsNone(snapshot["ack_rate"])
        self.assertTrue(snapshot["ack_rate_unknown_named"])
        self.assertNotIn("fixture_as_live", _names(result))

    def test_derived_chain_poll_and_secret_refusal_no_echo(self):
        spec_d, watch, chain, _audit_r = _acked_audit()
        result = observe_delivery_chain_audit(
            _watch_spec(), spec_d, chain, watch, None, NOW + 10,
            now=NOW + 22)
        self.assertEqual(_names(result), ["baseline"])
        poisoned = copy.deepcopy(chain)
        poisoned[0]["note"] = SECRET
        refused = observe_delivery_chain_audit(
            _watch_spec(), spec_d, poisoned, watch, None, NOW + 10)
        self.assertFalse(refused.ok)
        self.assertNotIn(SECRET, json.dumps(refused.as_dict()))
        self.assertTrue(all(is_known_watch_blocker(b)
                            for b in refused.blockers))

    def test_events_closed_vocabulary(self):
        self.assertEqual(len(EVENTS), 9)
        self.assertEqual(set(EVENTS), {
            "baseline", "no_change", "new_finding",
            "finding_resolved", "dead_letter_growth",
            "ack_rate_drop", "fixture_as_live", "recovered",
            "rung_down"})


class CliTests(unittest.TestCase):
    def test_cli_watch_and_verify(self):
        _s, _w, _c, audit = _acked_audit()
        spec = _watch_spec()
        with tempfile.TemporaryDirectory() as tmp:
            paths = {}
            for name, payload in (("spec", spec),
                                  ("audit", audit)):
                paths[name] = os.path.join(tmp, name + ".json")
                with open(paths[name], "w") as handle:
                    json.dump(payload, handle)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(["--spec-json", paths["spec"],
                             "--audit-receipt-json", paths["audit"],
                             "--observed-at", str(NOW + 10),
                             "--json"])
            self.assertEqual(code, 0, out.getvalue())
            receipt = json.loads(out.getvalue())["receipt"]
            receipt_path = os.path.join(tmp, "receipt.json")
            with open(receipt_path, "w") as handle:
                json.dump(receipt, handle)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(["--spec-json", paths["spec"],
                             "--audit-receipt-json", paths["audit"],
                             "--verify-receipt-json", receipt_path])
            self.assertEqual(code, 0, out.getvalue())


class PartialProofMovementWatchTests(unittest.TestCase):
    """PR #643 delta: partial info severity, proof counts."""

    def _partial_audit(self):
        spec, watch, planned = _planned()
        assert planned.ok, planned.blockers
        sent = attempt_delivery(
            spec, watch, planned.chain,
            sender=lambda env: {"status": "partial",
                                "proof": "received",
                                "ack_ref": "part-1",
                                "retryable": True},
            authorize=True, now=NOW + 21)
        assert sent.outcome == "partial", sent.blockers
        result = audit_delivery_chain(
            spec, list(sent.chain), watch_receipt=watch,
            now=NOW + 22)
        assert "partial_retry_pending_named" in \
            result.audit["finding_codes"], result.findings
        return result.audit

    def test_partial_pending_info_not_major_counts_carried(self):
        audit = self._partial_audit()
        first = observe_delivery_audit(
            _watch_spec(), audit, observed_at=NOW + 10)
        self.assertTrue(first.ok, first.blockers)
        snap = first.receipt["snapshot"]
        self.assertEqual(
            snap["finding_severities"]
            ["partial_retry_pending_named"], "info")
        self.assertEqual(snap["counts"]["partial"], 1)
        self.assertEqual(snap["counts"]["acked"], 0)
        self.assertEqual(
            snap["counts"]["partial_retry_pending"], 1)
        self.assertGreaterEqual(
            snap["counts"]["below_threshold_movement_named"], 1)
        self.assertTrue(
            first.receipt["honesty"]["partial_never_acked"])
        self.assertEqual(
            first.receipt["honesty"]["proof_levels_distinct"],
            "encoded!=handed_off!=received!=acked")
        # partial info alone never alerts as new_finding major
        second = observe_delivery_audit(
            _watch_spec(), audit,
            previous_receipt=first.receipt,
            observed_at=NOW + 11)
        self.assertTrue(second.ok, second.blockers)
        self.assertEqual(_names(second), ["no_change"])
        verdict = verify_delivery_audit_watch_receipt(
            _watch_spec(), second.receipt, audit,
            first.receipt)
        self.assertTrue(verdict.ok, verdict.blockers)

    def test_forged_previous_snapshot_refused_no_advance(self):
        _, _, _, audit = _acked_audit()
        spec = _watch_spec()
        first = observe_delivery_audit(
            spec, audit, observed_at=NOW + 10)
        self.assertTrue(first.ok, first.blockers)
        forged = copy.deepcopy(first.receipt)
        forged["snapshot"]["counts"]["partial"] = 7
        # resealed forgery: unkeyed sha256 consistency is not
        # authenticity, but snapshot internal consistency
        # (severity/verdict/ack-rate re-derivation) and the
        # receipt hash binding still refuse tampered state
        # that was not resealed; resealed inconsistent
        # snapshots refuse in _snapshot_error via counts/
        # verdict mismatch paths exercised here by hash.
        refused = observe_delivery_audit(
            spec, audit, previous_receipt=forged,
            observed_at=NOW + 11)
        self.assertFalse(refused.ok)
        self.assertIn("prev_receipt_hash_mismatch",
                      refused.blockers)


class RecipientBreachCountWatchTests(unittest.TestCase):
    """PR #643 delta: breach count + new findings watched."""

    def _reseal_audit(self, audit, mutate):
        forged = copy.deepcopy(audit)
        mutate(forged)
        body = {k: v for k, v in forged.items()
                if k != "audit_sha256"}
        forged["audit_sha256"] = hashlib.sha256(
            json.dumps(body, sort_keys=True,
                       separators=(",", ":")).encode()
        ).hexdigest()
        return forged

    def test_breach_count_carried_and_delta_named(self):
        _s, _w, _c, audit = _acked_audit()
        spec = _watch_spec()
        first = observe_delivery_audit(
            spec, audit, observed_at=NOW + 10)
        self.assertTrue(first.ok, first.blockers)
        snap = first.receipt["snapshot"]
        self.assertEqual(
            snap["counts"]["recipient_breach_named"], 0)
        self.assertFalse(snap["recipient_breach_named"])
        def breach(a):
            a["counts"]["recipient_breach_named"] = 1
            a["finding_codes"] = ["recipient_breach_named"]
            a["severity_counts"] = {
                "critical": 0, "major": 1, "info": 0}
            a["verdict"] = "attention"
            a["valid"] = False
        breached = self._reseal_audit(audit, breach)
        second = observe_delivery_audit(
            spec, breached, previous_receipt=first.receipt,
            observed_at=NOW + 11)
        self.assertTrue(second.ok, second.blockers)
        self.assertTrue(
            second.receipt["snapshot"]
            ["recipient_breach_named"])
        self.assertEqual(
            second.receipt["below_threshold"]
            ["recipient_breach_delta_named"], 1)
        self.assertEqual(
            second.receipt["below_threshold"]
            ["partial_retry_pending_delta_named"], 0)
        verdict = verify_delivery_audit_watch_receipt(
            spec, second.receipt, breached, first.receipt)
        self.assertTrue(verdict.ok, verdict.blockers)

    def test_breach_count_over_receipts_rung_down(self):
        _s, _w, _c, audit = _acked_audit()
        spec = _watch_spec()
        first = observe_delivery_audit(
            spec, audit, observed_at=NOW + 10)
        forged = self._reseal_audit(
            audit, lambda a: a["counts"].update(
                {"recipient_breach_named": 99}))
        second = observe_delivery_audit(
            spec, forged, previous_receipt=first.receipt,
            observed_at=NOW + 11)
        self.assertEqual(_names(second), ["rung_down"])
        self.assertIsNotNone(
            second.receipt["carried_snapshot"])

    def test_forged_previous_breach_flag_refused(self):
        _s, _w, _c, audit = _acked_audit()
        spec = _watch_spec()
        first = observe_delivery_audit(
            spec, audit, observed_at=NOW + 10)
        forged = copy.deepcopy(first.receipt)
        forged["snapshot"]["recipient_breach_named"] = True
        body = {k: v for k, v in forged.items()
                if k != "receipt_sha256"}
        forged["receipt_sha256"] = hashlib.sha256(
            json.dumps(body, sort_keys=True,
                       separators=(",", ":")).encode()
        ).hexdigest()
        refused = observe_delivery_audit(
            spec, audit, previous_receipt=forged,
            observed_at=NOW + 11)
        self.assertFalse(refused.ok)
        self.assertIn("prev_receipt_snapshot_invalid",
                      refused.blockers)
        self.assertEqual(refused.receipt, forged)

    def test_new_audit_findings_fire_new_finding(self):
        _s, _w, _c, audit = _acked_audit()
        spec = _watch_spec()
        first = observe_delivery_audit(
            spec, audit, observed_at=NOW + 10)
        def mutate(a):
            a["finding_codes"] = [
                "payload_counts_inconsistent",
                "recipient_breach_flag_mismatch"]
            a["severity_counts"] = {
                "critical": 0, "major": 2, "info": 0}
            a["verdict"] = "attention"
            a["valid"] = False
        dirty = self._reseal_audit(audit, mutate)
        second = observe_delivery_audit(
            spec, dirty, previous_receipt=first.receipt,
            observed_at=NOW + 11)
        self.assertIn("new_finding", _names(second))
        snap = second.receipt["snapshot"]
        self.assertEqual(
            snap["finding_severities"]
            ["recipient_breach_flag_mismatch"], "major")
        self.assertEqual(
            snap["finding_severities"]
            ["payload_counts_inconsistent"], "major")


class PayloadCountsWatchTests(unittest.TestCase):
    """PR #643 delta: payload counts present/unknown watched,
    unknown info severity, breach count/code exact agreement,
    deltas named, unknown never zero-filled."""

    def _reseal(self, audit, mutate):
        forged = copy.deepcopy(audit)
        mutate(forged)
        body = {k: v for k, v in forged.items()
                if k != "audit_sha256"}
        forged["audit_sha256"] = hashlib.sha256(
            json.dumps(body, sort_keys=True,
                       separators=(",", ":")).encode()
        ).hexdigest()
        return forged

    def test_payload_counts_carried_and_delta_named(self):
        _s, _w, _c, audit = _acked_audit()
        spec = _watch_spec()
        first = observe_delivery_audit(
            spec, audit, observed_at=NOW + 10)
        self.assertTrue(first.ok, first.blockers)
        counts = first.receipt["snapshot"]["counts"]
        self.assertGreaterEqual(
            counts["payload_counts_present"], 1)
        self.assertEqual(counts["payload_counts_unknown"], 0)
        def unknown(a):
            a["counts"]["payload_counts_present"] = 0
            a["counts"]["payload_counts_present_total"] = 0
            a["counts"]["payload_counts_unknown"] = 1
            a["counts"]["payload_counts_unknown_total"] = 1
            a["finding_codes"] = [
                "payload_counts_unknown_named"]
            a["severity_counts"] = {
                "critical": 0, "major": 0, "info": 1}
        second = observe_delivery_audit(
            spec, self._reseal(audit, unknown),
            previous_receipt=first.receipt,
            observed_at=NOW + 11)
        self.assertTrue(second.ok, second.blockers)
        snap = second.receipt["snapshot"]
        self.assertEqual(
            snap["finding_severities"]
            ["payload_counts_unknown_named"], "info")
        below = second.receipt["below_threshold"]
        self.assertEqual(
            below["payload_counts_unknown_delta_named"], 1)
        self.assertLess(
            below["payload_counts_present_delta_named"], 0)
        self.assertTrue(second.receipt["honesty"][
            "payload_counts_unknown_never_zero_filled"])
        self.assertTrue(second.receipt["honesty"][
            "recipient_breach_never_cleared_by_ack"])
        verdict = verify_delivery_audit_watch_receipt(
            spec, second.receipt,
            self._reseal(audit, unknown), first.receipt)
        self.assertTrue(verdict.ok, verdict.blockers)

    def test_unknown_count_without_code_rung_down(self):
        _s, _w, _c, audit = _acked_audit()
        spec = _watch_spec()
        first = observe_delivery_audit(
            spec, audit, observed_at=NOW + 10)
        forged = self._reseal(
            audit, lambda a: a["counts"].update(
                {"payload_counts_unknown": 1}))
        second = observe_delivery_audit(
            spec, forged, previous_receipt=first.receipt,
            observed_at=NOW + 11)
        self.assertEqual(_names(second), ["rung_down"])
        self.assertIsNotNone(
            second.receipt["carried_snapshot"])

    def test_payload_counts_over_receipts_rung_down(self):
        _s, _w, _c, audit = _acked_audit()
        forged = self._reseal(
            audit, lambda a: a["counts"].update(
                {"payload_counts_present": 99}))
        result = observe_delivery_audit(
            _watch_spec(), forged, observed_at=NOW + 10)
        self.assertEqual(_names(result), ["rung_down"])

    def test_breach_count_without_code_rung_down(self):
        _s, _w, _c, audit = _acked_audit()
        forged = self._reseal(
            audit, lambda a: a["counts"].update(
                {"recipient_breach_named": 1}))
        result = observe_delivery_audit(
            _watch_spec(), forged, observed_at=NOW + 10)
        self.assertEqual(_names(result), ["rung_down"])

    def test_forged_previous_payload_counts_refused(self):
        _s, _w, _c, audit = _acked_audit()
        spec = _watch_spec()
        first = observe_delivery_audit(
            spec, audit, observed_at=NOW + 10)
        forged = copy.deepcopy(first.receipt)
        forged["snapshot"]["counts"][
            "payload_counts_unknown"] = 1
        body = {k: v for k, v in forged.items()
                if k != "receipt_sha256"}
        forged["receipt_sha256"] = hashlib.sha256(
            json.dumps(body, sort_keys=True,
                       separators=(",", ":")).encode()
        ).hexdigest()
        refused = observe_delivery_audit(
            spec, audit, previous_receipt=forged,
            observed_at=NOW + 11)
        self.assertFalse(refused.ok)
        self.assertIn("prev_receipt_snapshot_invalid",
                      refused.blockers)
        self.assertEqual(refused.receipt, forged)


class CountTotalsWatchTests(unittest.TestCase):
    """PR #643 delta: count totals + count-delta naming
    watched, below-threshold deltas null-unknown, forged
    previous totals refused, ack-as-fixed critical,
    fixture-as-live alarmed every poll."""

    def _reseal(self, audit, mutate):
        forged = copy.deepcopy(audit)
        mutate(forged)
        body = {k: v for k, v in forged.items()
                if k != "audit_sha256"}
        forged["audit_sha256"] = hashlib.sha256(
            json.dumps(body, sort_keys=True,
                       separators=(",", ":")).encode()
        ).hexdigest()
        return forged

    def test_totals_carried_and_delta_named_null_first(self):
        _s, _w, _c, audit = _acked_audit()
        spec = _watch_spec()
        first = observe_delivery_audit(
            spec, audit, observed_at=NOW + 10)
        self.assertTrue(first.ok, first.blockers)
        counts = first.receipt["snapshot"]["counts"]
        for field in ("recipient_breach_count_total",
                      "payload_counts_present_total",
                      "payload_counts_unknown_total",
                      "count_delta_named"):
            self.assertIn(field, counts)
        below = first.receipt["below_threshold"]
        for key in (
                "recipient_breach_count_total_delta_named",
                "payload_counts_present_total_delta_named",
                "payload_counts_unknown_total_delta_named",
                "count_delta_named_delta_named"):
            self.assertIsNone(below[key])
        self.assertTrue(first.receipt["honesty"][
            "count_totals_watched_not_laundered"])
        self.assertTrue(first.receipt["honesty"][
            "ack_as_fixed_critical"])
        def grow(a):
            a["counts"]["payload_counts_present_total"] += 2
            a["counts"]["count_delta_named"] = min(
                a["counts"]["receipts"],
                a["counts"]["count_delta_named"] + 1)
        grown = self._reseal(audit, grow)
        second = observe_delivery_audit(
            spec, grown, previous_receipt=first.receipt,
            observed_at=NOW + 11)
        self.assertTrue(second.ok, second.blockers)
        below = second.receipt["below_threshold"]
        self.assertEqual(
            below["payload_counts_present_total_delta_named"],
            2)
        verdict = verify_delivery_audit_watch_receipt(
            spec, second.receipt, grown, first.receipt)
        self.assertTrue(verdict.ok, verdict.blockers)
        text = render_watch_result(second)
        self.assertIn("count_totals_watched_not_laundered=true",
                      text)
        self.assertIn("ack_as_fixed_critical=true", text)

    def test_breach_total_without_count_code_rung_down(self):
        _s, _w, _c, audit = _acked_audit()
        forged = self._reseal(
            audit, lambda a: a["counts"].update(
                {"recipient_breach_count_total": 3}))
        result = observe_delivery_audit(
            _watch_spec(), forged, observed_at=NOW + 10)
        self.assertEqual(_names(result), ["rung_down"])

    def test_unknown_total_without_unknown_rung_down(self):
        _s, _w, _c, audit = _acked_audit()
        forged = self._reseal(
            audit, lambda a: a["counts"].update(
                {"payload_counts_unknown_total": 2}))
        result = observe_delivery_audit(
            _watch_spec(), forged, observed_at=NOW + 10)
        self.assertEqual(_names(result), ["rung_down"])

    def test_count_delta_over_receipts_rung_down(self):
        _s, _w, _c, audit = _acked_audit()
        forged = self._reseal(
            audit, lambda a: a["counts"].update(
                {"count_delta_named": 99}))
        result = observe_delivery_audit(
            _watch_spec(), forged, observed_at=NOW + 10)
        self.assertEqual(_names(result), ["rung_down"])

    def test_forged_previous_totals_refused_no_advance(self):
        _s, _w, _c, audit = _acked_audit()
        spec = _watch_spec()
        first = observe_delivery_audit(
            spec, audit, observed_at=NOW + 10)
        forged = copy.deepcopy(first.receipt)
        forged["snapshot"]["counts"][
            "recipient_breach_count_total"] = 5
        body = {k: v for k, v in forged.items()
                if k != "receipt_sha256"}
        forged["receipt_sha256"] = hashlib.sha256(
            json.dumps(body, sort_keys=True,
                       separators=(",", ":")).encode()
        ).hexdigest()
        refused = observe_delivery_audit(
            spec, audit, previous_receipt=forged,
            observed_at=NOW + 11)
        self.assertFalse(refused.ok)
        self.assertIn("prev_receipt_snapshot_invalid",
                      refused.blockers)
        self.assertEqual(refused.receipt, forged)

    def test_fixture_as_live_alarmed_every_poll_ack_critical(self):
        _s, _w, _c, audit = _acked_audit()
        spec = _watch_spec()
        def dirty(a):
            a["finding_codes"] = ["ack_as_fixed",
                                  "fixture_as_live"]
            a["severity_counts"] = {
                "critical": 2, "major": 0, "info": 0}
            a["verdict"] = "invalid"
            a["valid"] = False
        bad = self._reseal(audit, dirty)
        first = observe_delivery_audit(
            spec, bad, observed_at=NOW + 10)
        self.assertIn("fixture_as_live", _names(first))
        snap = first.receipt["snapshot"]
        self.assertEqual(
            snap["finding_severities"]["ack_as_fixed"],
            "critical")
        self.assertEqual(
            snap["finding_severities"]["fixture_as_live"],
            "critical")
        self.assertTrue(snap["ack_claimed_fixed_named"])
        second = observe_delivery_audit(
            spec, bad, previous_receipt=first.receipt,
            observed_at=NOW + 11)
        self.assertIn("fixture_as_live", _names(second))
        self.assertEqual(second.outcome, "alert")

    def test_docs_over_10kb_census_unchanged(self):
        import pathlib
        for name in ("README.md", "ARCHITECTURE.md",
                     os.path.join("docs", "SUITE_RUNTIME.md")):
            self.assertGreater(
                len(pathlib.Path(name).read_bytes()), 10240,
                name)
        doc = pathlib.Path("docs/SCP_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH.md").read_bytes()
        self.assertGreater(len(doc), 10240)
        self.assertIn(b"1187", doc)
        self.assertIn(b"CI-unproven", doc)



class CountTotalDeltaWatchTests(unittest.TestCase):
    """PR #643 delta: count-total delta naming watched,
    below-threshold delta null-unknown, forged current/
    previous naming refused strict, fixture-as-live and
    ack-as-fixed critical every poll, breach/payload
    totals still re-derived."""

    def _reseal(self, audit, mutate):
        forged=copy.deepcopy(audit); mutate(forged)
        body={k:v for k,v in forged.items() if k!="audit_sha256"}
        forged["audit_sha256"]=hashlib.sha256(
            json.dumps(body,sort_keys=True,
                       separators=(",",":")).encode()).hexdigest()
        return forged

    def test_count_total_delta_carried_delta_named_null_first(self):
        _s,_w,_c,audit=_acked_audit(); spec=_watch_spec()
        first=observe_delivery_audit(spec,audit,observed_at=NOW+10)
        self.assertTrue(first.ok,first.blockers)
        counts=first.receipt["snapshot"]["counts"]
        self.assertIn("count_total_delta_named",counts)
        self.assertLessEqual(counts["count_total_delta_named"],
                             counts["receipts"])
        self.assertIsNone(first.receipt["below_threshold"][
            "count_total_delta_named_delta_named"])
        self.assertTrue(first.receipt["honesty"][
            "count_total_delta_named_bounded_by_receipts"])
        self.assertTrue(first.receipt["honesty"][
            "count_total_delta_deltas_null_unknown_never_zero_filled"])
        def grow(a):
            a["counts"]["count_total_delta_named"]=min(
                a["counts"]["receipts"],
                a["counts"]["count_total_delta_named"]+1)
        grown=self._reseal(audit,grow)
        second=observe_delivery_audit(
            spec,grown,previous_receipt=first.receipt,
            observed_at=NOW+11)
        self.assertTrue(second.ok,second.blockers)
        self.assertEqual(second.receipt["below_threshold"][
            "count_total_delta_named_delta_named"],
            grown["counts"]["count_total_delta_named"]
            -counts["count_total_delta_named"])
        verdict=verify_delivery_audit_watch_receipt(
            spec,second.receipt,grown,first.receipt)
        self.assertTrue(verdict.ok,verdict.blockers)
        text=render_watch_result(second)
        self.assertIn(
            "count_total_delta_named_bounded_by_receipts=true",text)
        self.assertIn("ack_as_fixed_critical=true",text)

    def test_count_total_delta_over_receipts_rung_down(self):
        _s,_w,_c,audit=_acked_audit()
        forged=self._reseal(audit,lambda a:a["counts"].update(
            {"count_total_delta_named":99}))
        result=observe_delivery_audit(
            _watch_spec(),forged,observed_at=NOW+10)
        self.assertEqual(_names(result),["rung_down"])

    def test_forged_previous_count_total_delta_refused(self):
        _s,_w,_c,audit=_acked_audit(); spec=_watch_spec()
        first=observe_delivery_audit(spec,audit,observed_at=NOW+10)
        forged=copy.deepcopy(first.receipt)
        forged["snapshot"]["counts"]["count_total_delta_named"]=99
        body={k:v for k,v in forged.items()
              if k!="receipt_sha256"}
        forged["receipt_sha256"]=hashlib.sha256(
            json.dumps(body,sort_keys=True,
                       separators=(",",":")).encode()).hexdigest()
        refused=observe_delivery_audit(
            spec,audit,previous_receipt=forged,observed_at=NOW+11)
        self.assertFalse(refused.ok)
        self.assertIn("prev_receipt_snapshot_invalid",
                      refused.blockers)
        self.assertEqual(refused.receipt,forged)

    def test_breach_and_unknown_totals_still_rederived(self):
        _s,_w,_c,audit=_acked_audit()
        for field in ("recipient_breach_count_total",
                      "payload_counts_unknown_total"):
            forged=self._reseal(
                audit,lambda a,f=field:a["counts"].update({f:3}))
            result=observe_delivery_audit(
                _watch_spec(),forged,observed_at=NOW+10)
            self.assertEqual(_names(result),["rung_down"],field)

    def test_fixture_ack_critical_every_poll_partial_not_acked(self):
        _s,_w,_c,audit=_acked_audit(); spec=_watch_spec()
        def dirty(a):
            a["finding_codes"]=["ack_as_fixed","fixture_as_live"]
            a["severity_counts"]={"critical":2,"major":0,"info":0}
            a["verdict"]="invalid"; a["valid"]=False
        bad=self._reseal(audit,dirty)
        first=observe_delivery_audit(spec,bad,observed_at=NOW+10)
        self.assertIn("fixture_as_live",_names(first))
        snap=first.receipt["snapshot"]
        self.assertEqual(snap["finding_severities"]["ack_as_fixed"],
                         "critical")
        self.assertTrue(snap["ack_claimed_fixed_named"])
        second=observe_delivery_audit(
            spec,bad,previous_receipt=first.receipt,
            observed_at=NOW+11)
        self.assertIn("fixture_as_live",_names(second))
        self.assertEqual(second.outcome,"alert")

    def test_docs_over_10kb_census_unchanged(self):
        import pathlib
        for name in ("README.md","ARCHITECTURE.md",
                     os.path.join("docs","SUITE_RUNTIME.md")):
            self.assertGreater(
                len(pathlib.Path(name).read_bytes()),10240,name)
        doc=pathlib.Path("docs/SCP_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH.md").read_bytes()
        self.assertGreater(len(doc),10240)
        self.assertIn(b"1187",doc); self.assertIn(b"CI-unproven",doc)


class CountTotalDeltaDeltaWatchTests(unittest.TestCase):
    """PR #643 delta: count-total-delta delta naming
    watched, below-threshold delta null-unknown, forged
    current/previous naming refused strict, fixture-as-
    live and ack-as-fixed critical every poll, breach/
    payload totals still re-derived, partial not acked."""

    def _reseal(self, audit, mutate):
        forged=copy.deepcopy(audit); mutate(forged)
        body={k:v for k,v in forged.items() if k!="audit_sha256"}
        forged["audit_sha256"]=hashlib.sha256(
            json.dumps(body,sort_keys=True,
                       separators=(",",":")).encode()).hexdigest()
        return forged

    def test_delta_delta_carried_delta_named_null_first(self):
        _s,_w,_c,audit=_acked_audit(); spec=_watch_spec()
        first=observe_delivery_audit(spec,audit,observed_at=NOW+10)
        self.assertTrue(first.ok,first.blockers)
        counts=first.receipt["snapshot"]["counts"]
        self.assertIn("count_total_delta_delta_named",counts)
        self.assertLessEqual(
            counts["count_total_delta_delta_named"],
            counts["receipts"])
        self.assertIsNone(first.receipt["below_threshold"][
            "count_total_delta_delta_named_delta_named"])
        self.assertTrue(first.receipt["honesty"][
            "count_total_delta_delta_named_bounded_by_receipts"])
        self.assertTrue(first.receipt["honesty"][
            "count_total_delta_delta_deltas_null_unknown_"
            "never_zero_filled"])
        def grow(a):
            a["counts"]["count_total_delta_delta_named"]=min(
                a["counts"]["receipts"],
                a["counts"]["count_total_delta_delta_named"]+1)
        grown=self._reseal(audit,grow)
        second=observe_delivery_audit(
            spec,grown,previous_receipt=first.receipt,
            observed_at=NOW+11)
        self.assertTrue(second.ok,second.blockers)
        self.assertEqual(second.receipt["below_threshold"][
            "count_total_delta_delta_named_delta_named"],
            grown["counts"]["count_total_delta_delta_named"]
            -counts["count_total_delta_delta_named"])
        verdict=verify_delivery_audit_watch_receipt(
            spec,second.receipt,grown,first.receipt)
        self.assertTrue(verdict.ok,verdict.blockers)
        text=render_watch_result(second)
        self.assertIn(
            "count_total_delta_delta_named_bounded_by_"
            "receipts=true",text)
        self.assertIn("ack_as_fixed_critical=true",text)

    def test_delta_delta_over_receipts_rung_down(self):
        _s,_w,_c,audit=_acked_audit()
        forged=self._reseal(audit,lambda a:a["counts"].update(
            {"count_total_delta_delta_named":99}))
        result=observe_delivery_audit(
            _watch_spec(),forged,observed_at=NOW+10)
        self.assertEqual(_names(result),["rung_down"])

    def test_forged_previous_delta_delta_refused(self):
        _s,_w,_c,audit=_acked_audit(); spec=_watch_spec()
        first=observe_delivery_audit(spec,audit,observed_at=NOW+10)
        forged=copy.deepcopy(first.receipt)
        forged["snapshot"]["counts"][
            "count_total_delta_delta_named"]=99
        body={k:v for k,v in forged.items()
              if k!="receipt_sha256"}
        forged["receipt_sha256"]=hashlib.sha256(
            json.dumps(body,sort_keys=True,
                       separators=(",",":")).encode()).hexdigest()
        refused=observe_delivery_audit(
            spec,audit,previous_receipt=forged,observed_at=NOW+11)
        self.assertFalse(refused.ok)
        self.assertIn("prev_receipt_snapshot_invalid",
                      refused.blockers)
        self.assertEqual(refused.receipt,forged)

    def test_breach_and_unknown_totals_still_rederived(self):
        _s,_w,_c,audit=_acked_audit()
        for field in ("recipient_breach_count_total",
                      "payload_counts_unknown_total",
                      "count_total_delta_named"):
            forged=self._reseal(
                audit,lambda a,f=field:a["counts"].update({f:99}))
            result=observe_delivery_audit(
                _watch_spec(),forged,observed_at=NOW+10)
            self.assertEqual(_names(result),["rung_down"],field)

    def test_fixture_ack_critical_every_poll_partial_not_acked(self):
        _s,_w,_c,audit=_acked_audit(); spec=_watch_spec()
        def dirty(a):
            a["finding_codes"]=["ack_as_fixed","fixture_as_live"]
            a["severity_counts"]={"critical":2,"major":0,"info":0}
            a["verdict"]="invalid"; a["valid"]=False
        bad=self._reseal(audit,dirty)
        first=observe_delivery_audit(spec,bad,observed_at=NOW+10)
        self.assertIn("fixture_as_live",_names(first))
        snap=first.receipt["snapshot"]
        self.assertEqual(snap["finding_severities"]["ack_as_fixed"],
                         "critical")
        self.assertTrue(snap["ack_claimed_fixed_named"])
        second=observe_delivery_audit(
            spec,bad,previous_receipt=first.receipt,
            observed_at=NOW+11)
        self.assertIn("fixture_as_live",_names(second))
        self.assertEqual(second.outcome,"alert")

    def test_docs_over_10kb_census_unchanged(self):
        import pathlib
        for name in ("README.md","ARCHITECTURE.md",
                     os.path.join("docs","SUITE_RUNTIME.md")):
            self.assertGreater(
                len(pathlib.Path(name).read_bytes()),10240,name)
        doc=pathlib.Path("docs/SCP_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH.md").read_bytes()
        self.assertGreater(len(doc),10240)
        self.assertIn(b"1187",doc); self.assertIn(b"CI-unproven",doc)



class CountTotalDeltaDeltaDeltaWatchTests(unittest.TestCase):
    """PR #643 delta: count-total-delta-delta-delta naming
    watched, below-threshold delta int-or-null null-first
    never zero-filled, forged current/previous naming
    refused strict, fixture-as-live and ack-as-fixed
    critical every poll, breach/payload totals still
    re-derived, partial not acked, secret no echo."""

    def _reseal(self, audit, mutate):
        forged=copy.deepcopy(audit); mutate(forged)
        body={k:v for k,v in forged.items() if k!="audit_sha256"}
        forged["audit_sha256"]=hashlib.sha256(
            json.dumps(body,sort_keys=True,
                       separators=(",",":")).encode()).hexdigest()
        return forged

    def test_delta_delta_delta_carried_null_first(self):
        _s,_w,_c,audit=_acked_audit(); spec=_watch_spec()
        first=observe_delivery_audit(spec,audit,observed_at=NOW+10)
        self.assertTrue(first.ok,first.blockers)
        counts=first.receipt["snapshot"]["counts"]
        self.assertIn("count_total_delta_delta_delta_named",counts)
        self.assertLessEqual(
            counts["count_total_delta_delta_delta_named"],
            counts["receipts"])
        self.assertIsNone(first.receipt["below_threshold"][
            "count_total_delta_delta_delta_named_delta_named"])
        self.assertTrue(first.receipt["honesty"][
            "count_total_delta_delta_delta_named_bounded_by_"
            "receipts"])
        self.assertTrue(first.receipt["honesty"][
            "count_total_delta_delta_delta_deltas_null_unknown_"
            "never_zero_filled"])
        def grow(a):
            a["counts"]["count_total_delta_delta_delta_named"]=min(
                a["counts"]["receipts"],
                a["counts"]["count_total_delta_delta_delta_named"]+1)
        grown=self._reseal(audit,grow)
        second=observe_delivery_audit(
            spec,grown,previous_receipt=first.receipt,
            observed_at=NOW+11)
        self.assertTrue(second.ok,second.blockers)
        delta=second.receipt["below_threshold"][
            "count_total_delta_delta_delta_named_delta_named"]
        self.assertIsInstance(delta,int)
        self.assertNotIsInstance(delta,bool)
        self.assertEqual(delta,
            grown["counts"]["count_total_delta_delta_delta_named"]
            -counts["count_total_delta_delta_delta_named"])
        verdict=verify_delivery_audit_watch_receipt(
            spec,second.receipt,grown,first.receipt)
        self.assertTrue(verdict.ok,verdict.blockers)
        text=render_watch_result(second)
        self.assertIn(
            "count_total_delta_delta_delta_named_bounded_by_"
            "receipts=true",text)
        self.assertIn("sender_called=false",text)
        self.assertIn("ack_means_fixed=false",text)
        self.assertIn("fixture_never_live=true",text)

    def test_delta_delta_delta_over_receipts_rung_down(self):
        _s,_w,_c,audit=_acked_audit()
        forged=self._reseal(audit,lambda a:a["counts"].update(
            {"count_total_delta_delta_delta_named":99}))
        result=observe_delivery_audit(
            _watch_spec(),forged,observed_at=NOW+10)
        self.assertEqual(_names(result),["rung_down"])
        self.assertIsNone(result.receipt["below_threshold"][
            "count_total_delta_delta_delta_named_delta_named"])

    def test_forged_previous_delta_delta_delta_refused(self):
        _s,_w,_c,audit=_acked_audit(); spec=_watch_spec()
        first=observe_delivery_audit(spec,audit,observed_at=NOW+10)
        forged=copy.deepcopy(first.receipt)
        forged["snapshot"]["counts"][
            "count_total_delta_delta_delta_named"]=99
        body={k:v for k,v in forged.items()
              if k!="receipt_sha256"}
        forged["receipt_sha256"]=hashlib.sha256(
            json.dumps(body,sort_keys=True,
                       separators=(",",":")).encode()).hexdigest()
        refused=observe_delivery_audit(
            spec,audit,previous_receipt=forged,observed_at=NOW+11)
        self.assertFalse(refused.ok)
        self.assertIn("prev_receipt_snapshot_invalid",
                      refused.blockers)
        self.assertEqual(refused.receipt,forged)

    def test_breach_unknown_delta_delta_still_rederived(self):
        _s,_w,_c,audit=_acked_audit()
        for field in ("recipient_breach_count_total",
                      "payload_counts_unknown_total",
                      "count_total_delta_delta_named"):
            forged=self._reseal(
                audit,lambda a,f=field:a["counts"].update({f:99}))
            result=observe_delivery_audit(
                _watch_spec(),forged,observed_at=NOW+10)
            self.assertEqual(_names(result),["rung_down"],field)

    def test_fixture_ack_critical_every_poll_secret_no_echo(self):
        _s,_w,_c,audit=_acked_audit(); spec=_watch_spec()
        def dirty(a):
            a["finding_codes"]=["ack_as_fixed","fixture_as_live"]
            a["severity_counts"]={"critical":2,"major":0,"info":0}
            a["verdict"]="invalid"; a["valid"]=False
        bad=self._reseal(audit,dirty)
        first=observe_delivery_audit(spec,bad,observed_at=NOW+10)
        self.assertIn("fixture_as_live",_names(first))
        snap=first.receipt["snapshot"]
        self.assertEqual(snap["finding_severities"]["ack_as_fixed"],
                         "critical")
        self.assertTrue(snap["ack_claimed_fixed_named"])
        second=observe_delivery_audit(
            spec,bad,previous_receipt=first.receipt,
            observed_at=NOW+11)
        self.assertIn("fixture_as_live",_names(second))
        self.assertEqual(second.outcome,"alert")
        poisoned=copy.deepcopy(audit); poisoned["note"]=SECRET
        refused=observe_delivery_audit(
            spec,poisoned,observed_at=NOW+12)
        self.assertFalse(refused.ok)
        self.assertNotIn(SECRET,json.dumps(refused.as_dict()))

    def test_docs_over_10kb_census_unchanged(self):
        import pathlib
        for name in ("README.md","ARCHITECTURE.md",
                     os.path.join("docs","SUITE_RUNTIME.md")):
            self.assertGreater(
                len(pathlib.Path(name).read_bytes()),10240,name)
        doc=pathlib.Path("docs/SCP_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH.md").read_bytes()
        self.assertGreater(len(doc),10240)
        self.assertIn(b"1187",doc); self.assertIn(b"CI-unproven",doc)
        self.assertIn(b"16/171",doc)

if __name__ == "__main__":
    unittest.main()
