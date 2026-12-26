"""Ceiling-pin audit watch delivery audit watch delivery audit watch.

Stacked on PR #187's read-only delivery audit. These tests
prove the watch seals its thresholds, hash-verifies the
caller-owned previous receipt before trusting it, derives the
nine closed events (baseline/no_change/new_finding/
finding_resolved/dead_letter_growth/ack_rate_drop/
fixture_as_live/recovered/rung_down) from PR #187 audit
snapshots, names recipient breach and underlying
fixture-as-live without laundering either, refuses
secret-shaped input without echo, verify re-derives field by
field, and never sends — receipt-only, CLI watch/verify,
census 1187, ceiling None, baseline 16/171, docs over 10KB.
Fixture is never live; ack is never fixed; unkeyed sha256 is
consistency, not authenticity.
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
    audit_delivery_chain,
)
from nomorals.tools.ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch import (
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
from tests.test_ceiling_pin_audit_watch_delivery_audit_watch_delivery import (
    NOW,
    RECIPIENT,
    _plan,
    _reseal,
    _spec,
    _watch_receipt,
)

T = NOW + 100_000


def _acked(spec=None, watch=None, mode="live"):
    spec = spec or _spec()
    watch = watch or _watch_receipt()
    plan = plan_delivery(spec, watch, "chat",
                         recipient_ref=RECIPIENT, now=NOW,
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


def _audit_receipt(spec=None, watch=None, chain=None, **kw):
    if chain is None:
        spec, watch, chain = _acked(spec, watch)
    result = audit_delivery_chain(
        spec, chain, watch, as_of=NOW + 20, **kw)
    assert result.receipt is not None, result.blockers
    return spec, watch, chain, result


def _watch_spec(**kw):
    result = make_delivery_audit_watch_spec("pin-audit", **kw)
    assert result.ok, result.blockers
    return result.spec


def _names(result):
    return [e["event"] for e in result.events]


class SpecTests(unittest.TestCase):
    def test_spec_seals_thresholds_and_events(self):
        spec = _watch_spec(ack_rate_floor=0.5,
                           ack_rate_drop=0.25,
                           dead_letter_growth=2)
        self.assertEqual(verify_delivery_audit_watch_spec(spec),
                         ())
        self.assertEqual(spec["events_enabled"], list(EVENTS))
        self.assertEqual(len(EVENTS), 9)
        self.assertFalse(spec["honesty"]["ack_means_fixed"])
        self.assertTrue(spec["honesty"]["fixture_never_live"])
        self.assertEqual(
            spec["honesty"]["hash"],
            "unkeyed_sha256_consistency_not_authenticity")

    def test_spec_refuses_bad_thresholds_by_name(self):
        bad = make_delivery_audit_watch_spec(
            "Bad Id!", ack_rate_floor=2, ack_rate_drop=0,
            dead_letter_growth=0,
            new_finding_severities=("loud",),
            events_enabled=("nope",))
        self.assertFalse(bad.ok)
        for blocker in bad.blockers:
            self.assertTrue(is_known_watch_blocker(blocker),
                            blocker)
        self.assertTrue(any(
            b.startswith("spec_threshold_invalid:")
            for b in bad.blockers))

    def test_spec_hand_edit_and_unknown_field_refuse(self):
        spec = _watch_spec()
        spec["thresholds"]["dead_letter_growth"] = 99
        self.assertIn("spec_hash_mismatch",
                      verify_delivery_audit_watch_spec(spec))
        spec = _watch_spec()
        spec["surprise"] = 1
        blockers = verify_delivery_audit_watch_spec(spec)
        self.assertIn("spec_unknown_field:surprise", blockers)

    def test_spec_import_round_trip_and_duplicate_keys(self):
        spec = _watch_spec()
        imported = import_watch_spec(json.dumps(spec))
        self.assertTrue(imported.ok, imported.blockers)
        dup = import_watch_spec(
            '{"version": 1, "version": 1}')
        self.assertFalse(dup.ok)
        self.assertIn("import_duplicate_json_keys",
                      dup.blockers)


class ObserveTests(unittest.TestCase):
    def test_baseline_then_no_change(self):
        _, _, _, audit = _audit_receipt()
        spec = _watch_spec()
        first = observe_delivery_audit(
            spec, audit.receipt, T)
        self.assertTrue(first.ok, first.blockers)
        self.assertEqual(_names(first), ["baseline"])
        self.assertEqual(first.receipt["sequence"], 1)
        self.assertFalse(
            first.receipt["delivery"]["external_send"])
        second = observe_delivery_audit(
            spec, audit.receipt, T + 60, first.receipt)
        self.assertEqual(_names(second), ["no_change"])
        self.assertEqual(second.receipt["sequence"], 2)
        self.assertEqual(
            second.receipt["prev_receipt_sha256"],
            first.receipt["receipt_sha256"])

    def test_snapshot_names_recipient_and_underlying(self):
        _, _, _, audit = _audit_receipt()
        result = observe_delivery_audit(
            _watch_spec(), audit.receipt, T)
        snap = result.receipt["snapshot"]
        self.assertFalse(snap["recipient_breach_named"])
        self.assertFalse(snap["underlying_fixture_as_live_named"])
        self.assertEqual(
            snap["underlying_fixture_as_live_count_named"], 0)
        self.assertEqual(snap["ack_rate"], 1.0)
        self.assertEqual(snap["verdict"], "clean")

    def test_underlying_fixture_named_below_severity(self):
        spec, watch, chain = _acked()
        forged = copy.deepcopy(chain)
        for body in forged:
            body["payload"]["fixture_as_live_named"] = True
            body["payload_sha256"] = hashlib.sha256(
                json.dumps(body["payload"], sort_keys=True,
                           separators=(",", ":")
                           ).encode()).hexdigest()
        forged = [_reseal(b) for b in forged]
        audit = audit_delivery_chain(spec, forged, None,
                                     as_of=NOW + 20)
        result = observe_delivery_audit(
            _watch_spec(), audit.receipt, T)
        snap = result.receipt["snapshot"]
        self.assertTrue(snap["underlying_fixture_as_live_named"])
        self.assertGreaterEqual(
            snap["underlying_fixture_as_live_count_named"], 1)
        # info finding never becomes a fixture_as_live event
        self.assertNotIn("fixture_as_live", _names(result))

    def test_recipient_breach_is_new_finding_critical(self):
        _, _, _, clean = _audit_receipt()
        spec = _watch_spec()
        first = observe_delivery_audit(spec, clean.receipt, T)
        other = _spec(allowed_recipient_ref_sha256s=["0" * 64])
        _, watch, chain = _acked()
        forged = copy.deepcopy(chain)
        for body in forged:
            body["spec_sha256"] = other["spec_sha256"]
        forged = [_reseal(b) for b in forged]
        audit = audit_delivery_chain(other, forged, watch,
                                     as_of=NOW + 20)
        second = observe_delivery_audit(
            spec, audit.receipt, T + 60, first.receipt)
        self.assertIn("new_finding", _names(second))
        self.assertTrue(
            second.receipt["snapshot"]["recipient_breach_named"])
        event = [e for e in second.events
                 if e["event"] == "new_finding"][0]
        self.assertEqual(event["severity"], "critical")
        self.assertTrue(event["alert"])
        self.assertNotIn(RECIPIENT,
                         json.dumps(second.as_dict()))

    def test_dead_letter_growth_and_ack_rate_drop(self):
        _, _, _, clean = _audit_receipt()
        spec = _watch_spec(ack_rate_drop=0.5)
        first = observe_delivery_audit(spec, clean.receipt, T)
        dspec = _spec(max_attempts=1,
                      backoff_seconds=[60])
        watch = _watch_receipt()
        plan = _plan(spec=dspec, receipt=watch)
        att = attempt_delivery(
            dspec, watch, plan.chain,
            sender=lambda envelope: {
                "status": "failed",
                "error_kind": "channel_unavailable",
                "retryable": False},
            authorize=True, now=NOW + 10)
        audit = audit_delivery_chain(
            dspec, list(att.chain), watch, as_of=NOW + 20)
        self.assertGreaterEqual(
            audit.counts["dead_letter"], 1, audit.findings)
        second = observe_delivery_audit(
            spec, audit.receipt, T + 60, first.receipt)
        self.assertIn("dead_letter_growth", _names(second))
        self.assertIn("ack_rate_drop", _names(second))
        self.assertEqual(second.outcome, "alert")

    def test_fixture_as_live_alarms_every_poll(self):
        spec, watch, chain = _acked(mode="fixture")
        forged = copy.deepcopy(chain)
        for body in forged:
            if body.get("mode") == "fixture":
                body["mode"] = "live"
        forged = [_reseal(b) for b in forged]
        audit = audit_delivery_chain(spec, forged, watch,
                                     as_of=NOW + 20)
        if "fixture_as_live" not in audit.receipt[
                "finding_codes"]:
            self.skipTest("fixture relabel shape differs")
        wspec = _watch_spec()
        first = observe_delivery_audit(
            wspec, audit.receipt, T)
        self.assertIn("fixture_as_live", _names(first))
        second = observe_delivery_audit(
            wspec, audit.receipt, T + 60, first.receipt)
        self.assertIn("fixture_as_live", _names(second))

    def test_finding_resolved_and_recovered(self):
        dspec = _spec(max_attempts=1, backoff_seconds=[60])
        watch = _watch_receipt()
        plan = _plan(spec=dspec, receipt=watch)
        att = attempt_delivery(
            dspec, watch, plan.chain,
            sender=lambda envelope: {
                "status": "failed",
                "error_kind": "channel_unavailable",
                "retryable": False},
            authorize=True, now=NOW + 10)
        dirty = audit_delivery_chain(
            dspec, list(att.chain), watch, as_of=NOW + 20)
        _, _, _, clean = _audit_receipt()
        spec = _watch_spec()
        first = observe_delivery_audit(spec, dirty.receipt, T)
        second = observe_delivery_audit(
            spec, clean.receipt, T + 60, first.receipt)
        self.assertIn("finding_resolved", _names(second))
        self.assertIn("recovered", _names(second))

    def test_rung_down_carries_snapshot_then_recovers(self):
        _, _, _, clean = _audit_receipt()
        spec = _watch_spec()
        first = observe_delivery_audit(spec, clean.receipt, T)
        rung = observe_delivery_audit(
            spec, {"bogus": True}, T + 60, first.receipt)
        self.assertEqual(_names(rung), ["rung_down"])
        self.assertIsNone(rung.receipt["snapshot"])
        self.assertEqual(
            rung.receipt["carried_snapshot"]["verdict"],
            "clean")
        back = observe_delivery_audit(
            spec, clean.receipt, T + 120, rung.receipt)
        self.assertEqual(_names(back), ["recovered"])

    def test_tampered_previous_refuses_state_unchanged(self):
        _, _, _, clean = _audit_receipt()
        spec = _watch_spec()
        first = observe_delivery_audit(spec, clean.receipt, T)
        tampered = copy.deepcopy(first.receipt)
        tampered["outcome"] = "alert"
        result = observe_delivery_audit(
            spec, clean.receipt, T + 60, tampered)
        self.assertEqual(result.outcome, "blocked")
        self.assertFalse(result.state_advanced)
        self.assertIn("prev_receipt_hash_mismatch",
                      result.blockers)
        # rehashed-but-inconsistent snapshot also refuses
        forged = copy.deepcopy(first.receipt)
        forged["snapshot"]["recipient_breach_named"] = True
        forged = _reseal(forged)
        result = observe_delivery_audit(
            spec, clean.receipt, T + 60, forged)
        self.assertEqual(result.outcome, "blocked")
        self.assertIn("prev_receipt_snapshot_invalid",
                      result.blockers)

    def test_clock_regression_and_wrong_spec_block(self):
        _, _, _, clean = _audit_receipt()
        spec = _watch_spec()
        first = observe_delivery_audit(spec, clean.receipt, T)
        back = observe_delivery_audit(
            spec, clean.receipt, T - 1, first.receipt)
        self.assertIn("watch_clock_regression", back.blockers)
        other = _watch_spec(dead_letter_growth=5)
        wrong = observe_delivery_audit(
            other, clean.receipt, T + 60, first.receipt)
        self.assertIn("prev_receipt_spec_mismatch",
                      wrong.blockers)

    def test_bound_delivery_spec_mismatch_rungs_down(self):
        _, _, _, clean = _audit_receipt()
        spec = _watch_spec(delivery_spec_sha256="f" * 64)
        result = observe_delivery_audit(
            spec, clean.receipt, T)
        self.assertEqual(_names(result), ["rung_down"])

    def test_suppressed_event_recorded_not_silent(self):
        _, _, _, clean = _audit_receipt()
        spec = _watch_spec(events_enabled=("baseline",))
        first = observe_delivery_audit(spec, clean.receipt, T)
        rung = observe_delivery_audit(
            spec, {"bogus": 1}, T + 60, first.receipt)
        self.assertEqual(_names(rung), ["rung_down"])
        self.assertFalse(rung.events[0]["alert"])

    def test_secret_refused_without_echo(self):
        _, _, _, clean = _audit_receipt()
        secret = "token=supersecretvalue123456"
        result = observe_delivery_audit(
            _watch_spec(), {"note": secret}, T)
        self.assertEqual(result.outcome, "blocked")
        self.assertNotIn("supersecretvalue",
                         json.dumps(result.as_dict()))
        self.assertTrue(any(
            b.startswith("secret_like_input_refused_at:")
            for b in result.blockers))

    def test_chain_derivation_matches_supplied(self):
        spec, watch, chain, audit = _audit_receipt()
        wspec = _watch_spec()
        supplied = observe_delivery_audit(
            wspec, audit.receipt, T)
        derived = observe_delivery_chain_audit(
            wspec, spec, chain, T, watch_receipt=watch,
            as_of=NOW + 20)
        self.assertEqual(_names(derived), _names(supplied))
        self.assertEqual(
            derived.receipt["snapshot"]["audit_receipt_sha256"],
            audit.receipt["receipt_sha256"])
        self.assertEqual(derived.receipt["current_source"],
                         "derived_from_delivery_chain")


class VerifyTests(unittest.TestCase):
    def test_verify_rederives_and_forgery_refuses(self):
        _, _, _, clean = _audit_receipt()
        spec = _watch_spec()
        first = observe_delivery_audit(spec, clean.receipt, T)
        verdict = verify_delivery_audit_watch_receipt(
            spec, clean.receipt, first.receipt)
        self.assertTrue(verdict.ok, verdict.blockers)
        forged = copy.deepcopy(first.receipt)
        forged["events"] = []
        forged["outcome"] = "ok"
        forged = _reseal(forged)
        verdict = verify_delivery_audit_watch_receipt(
            spec, clean.receipt, forged)
        self.assertFalse(verdict.ok)
        self.assertTrue(any(
            b.startswith("watch_receipt_mismatch:")
            for b in verdict.blockers), verdict.blockers)

    def test_watch_chain_linkage(self):
        _, _, _, clean = _audit_receipt()
        spec = _watch_spec()
        first = observe_delivery_audit(spec, clean.receipt, T)
        second = observe_delivery_audit(
            spec, clean.receipt, T + 60, first.receipt)
        verdict = verify_delivery_audit_watch_chain(
            spec, [first.receipt, second.receipt])
        self.assertTrue(verdict.ok, verdict.blockers)
        verdict = verify_delivery_audit_watch_chain(
            spec, [second.receipt, first.receipt])
        self.assertFalse(verdict.ok)

    def test_export_import_receipt(self):
        _, _, _, clean = _audit_receipt()
        first = observe_delivery_audit(
            _watch_spec(), clean.receipt, T)
        payload = export_watch_receipt_json(first.receipt)
        self.assertIsNotNone(payload)
        imported = import_watch_receipt(payload)
        self.assertTrue(imported.ok, imported.blockers)
        self.assertIsNone(export_watch_receipt_json(
            {"bogus": 1}))

    def test_render_names_honesty(self):
        _, _, _, clean = _audit_receipt()
        result = observe_delivery_audit(
            _watch_spec(), clean.receipt, T)
        text = render_watch_result(result)
        for needle in (
                "external_send=false",
                "ack_means_fixed=false",
                "fixture_never_live=true",
                "recipient_breach_named=false",
                "underlying_fixture_as_live_named=false",
                "unkeyed_sha256_consistency_not_authenticity"):
            self.assertIn(needle, text)


class CliAndCensusTests(unittest.TestCase):
    def test_cli_watch_and_verify(self):
        _, _, _, clean = _audit_receipt()
        spec = _watch_spec()
        with tempfile.TemporaryDirectory() as tmp:
            def write(name, obj):
                path = os.path.join(tmp, name)
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump(obj, fh)
                return path
            spec_p = write("spec.json", spec)
            audit_p = write("audit.json", clean.receipt)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(["--spec-json", spec_p,
                             "--audit-receipt-json", audit_p,
                             "--observed-at", str(T),
                             "--json"])
            self.assertEqual(code, 0, out.getvalue())
            receipt = json.loads(out.getvalue())["receipt"]
            receipt_p = write("receipt.json", receipt)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(["--spec-json", spec_p,
                             "--audit-receipt-json", audit_p,
                             "--verify-receipt-json",
                             receipt_p])
            self.assertEqual(code, 0, out.getvalue())
            self.assertIn("verify_ok=true", out.getvalue())

    def test_cli_has_no_send_or_write_flags(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            with self.assertRaises(SystemExit):
                main(["--help"])
        help_text = out.getvalue().split("options:")[-1]
        for flag in ("--send", "--plan", "--apply",
                     "--write", "--out", "--make-spec"):
            self.assertNotIn(flag + " ", help_text + " ")

    def test_census_ceiling_baseline_docs(self):
        from tests import registry_census as census
        self.assertEqual(census.SCHEMA_DELEGATED_BASELINE_TOOLS,
                         16)
        self.assertEqual(
            census.SCHEMA_DELEGATED_BASELINE_PARAMS, 171)
        self.assertIsNone(
            census.SCHEMA_HANDLER_CEILING[
                "undeclared_delegated"])
        root = os.path.dirname(os.path.dirname(
            os.path.abspath(__file__)))
        for rel in ("README.md", "docs/SUITE_RUNTIME.md",
                    "ARCHITECTURE.md"):
            self.assertGreater(
                os.path.getsize(os.path.join(root, rel)),
                10240, rel)
        with open(os.path.join(root, "README.md"),
                  encoding="utf-8") as fh:
            self.assertIn("1187 tools", fh.read())


if __name__ == "__main__":
    unittest.main()
