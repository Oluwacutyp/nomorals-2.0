"""Ceiling-pin audit watch delivery audit watch: audit watch.

Stacked on PR #160's read-only delivery audit. These tests
prove the sealed spec/thresholds hash, the previous watch
receipt is hash-verified strict (rehashed-but-inconsistent
state refuses), the nine named events derive from audit
finding/count deltas (baseline, no_change, new_finding,
finding_resolved, dead_letter_growth, ack_rate_drop,
fixture_as_live critical, recovered, rung_down), delivery
is receipt-only with nothing sent, secret-shaped input
refuses un-echoed, verify re-derives field by field, and
the CLI is watch/verify only — census never written, no
ceiling raised, no --send flag.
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

from nomorals.tools.ceiling_pin_audit_watch_delivery import (
    attempt_delivery,
    plan_delivery,
)
from nomorals.tools.ceiling_pin_audit_watch_delivery_audit import (
    audit_delivery_chain,
)
from nomorals.tools.ceiling_pin_audit_watch_delivery_audit_watch import (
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
    verify_delivery_audit_watch_chain_receipt,
    verify_delivery_audit_watch_receipt,
    verify_delivery_audit_watch_spec,
)
from tests.test_ceiling_pin_audit_watch_delivery import (
    NOW,
    RECIPIENT,
    _alert_receipt,
    _plan,
    _reseal,
    _spec as _delivery_spec,
)
from tests.test_ceiling_pin_audit_watch_delivery_audit import (
    _acked_chain,
    _failed_chain,
)

T = NOW + 100_000


def _spec(**kwargs):
    result = make_delivery_audit_watch_spec(
        "ceiling-pin-audit", **kwargs)
    assert result.ok, result.blockers
    return result.spec


def _audit(spec=None, watch=None, chain=None, as_of=NOW + 20):
    if chain is None:
        spec, watch, chain = _acked_chain()
    result = audit_delivery_chain(spec, chain, watch,
                                  as_of=as_of)
    assert result.ok, result.blockers
    return result.receipt


def _names(result):
    return [e["event"] for e in result.events]


def _reseal_receipt(body):
    return _reseal(copy.deepcopy(body))


class SpecTests(unittest.TestCase):
    def test_spec_mints_sealed_with_thresholds(self):
        spec = _spec(ack_rate_floor=0.5)
        self.assertEqual(
            verify_delivery_audit_watch_spec(spec), ())
        self.assertEqual(spec["thresholds"]["ack_rate_floor"],
                         0.5)
        self.assertEqual(spec["events_enabled"], list(EVENTS))
        self.assertFalse(spec["honesty"]["built_in_send"])
        self.assertFalse(spec["honesty"]["ack_means_fixed"])
        self.assertEqual(
            spec["honesty"]["hash"],
            "unkeyed_sha256_consistency_not_authenticity")

    def test_spec_refuses_bad_thresholds_and_events(self):
        bad = make_delivery_audit_watch_spec(
            "Bad Id!", delivery_spec_sha256="nope",
            ack_rate_floor=2, ack_rate_drop=0,
            dead_letter_growth=0,
            new_finding_severities=["loud"],
            events_enabled=["exploded"])
        self.assertFalse(bad.ok)
        for blocker in (
                "spec_watch_id_malformed",
                "spec_delivery_spec_malformed",
                "spec_threshold_invalid:ack_rate_floor",
                "spec_threshold_invalid:ack_rate_drop",
                "spec_threshold_invalid:dead_letter_growth",
                "spec_threshold_invalid:"
                "new_finding_severities",
                "spec_events_enabled_invalid"):
            self.assertIn(blocker, bad.blockers)
        for blocker in bad.blockers:
            self.assertTrue(is_known_watch_blocker(blocker),
                            blocker)

    def test_spec_tamper_and_rehashed_honesty_strip_refuse(self):
        spec = _spec()
        edited = copy.deepcopy(spec)
        edited["thresholds"]["dead_letter_growth"] = 99
        self.assertIn(
            "spec_hash_mismatch",
            verify_delivery_audit_watch_spec(edited))
        stripped = copy.deepcopy(spec)
        stripped["honesty"]["external_send"] = True
        body = {k: v for k, v in stripped.items()
                if k != "spec_sha256"}
        stripped["spec_sha256"] = hashlib.sha256(json.dumps(
            body, sort_keys=True,
            separators=(",", ":")).encode()).hexdigest()
        self.assertIn(
            "spec_honesty_mismatch",
            verify_delivery_audit_watch_spec(stripped))

    def test_event_vocabulary_is_closed(self):
        self.assertEqual(len(EVENTS), len(set(EVENTS)))
        self.assertEqual(EVENTS, (
            "baseline", "no_change", "new_finding",
            "finding_resolved", "dead_letter_growth",
            "ack_rate_drop", "fixture_as_live", "recovered",
            "rung_down"))


class ObserveTests(unittest.TestCase):
    def test_baseline_then_no_change(self):
        spec, audit = _spec(), _audit()
        first = observe_delivery_audit(spec, audit, T)
        self.assertTrue(first.ok, first.blockers)
        self.assertEqual(_names(first), ["baseline"])
        self.assertEqual(first.receipt["sequence"], 1)
        self.assertEqual(
            first.receipt["delivery"]["mode"], "receipt_only")
        self.assertFalse(
            first.receipt["delivery"]["external_send"])
        second = observe_delivery_audit(
            spec, audit, T + 60, first.receipt)
        self.assertEqual(_names(second), ["no_change"])
        self.assertEqual(second.receipt["sequence"], 2)
        self.assertEqual(
            second.receipt["prev_receipt_sha256"],
            first.receipt["receipt_sha256"])

    def test_new_finding_and_dead_letter_growth(self):
        spec = _spec()
        first = observe_delivery_audit(spec, _audit(), T)
        dspec, watch, att = _failed_chain(retryable=False)
        dead = _audit(dspec, watch, list(att.chain))
        second = observe_delivery_audit(
            spec, dead, T + 60, first.receipt)
        self.assertEqual(second.outcome, "alert")
        self.assertIn("new_finding", _names(second))
        self.assertIn("dead_letter_growth", _names(second))
        self.assertIn("ack_rate_drop", _names(second))
        new = [e for e in second.events
               if e["event"] == "new_finding"][0]
        self.assertIn("dead_letter_unresolved",
                      new["detail"]["finding_codes"])

    def test_finding_resolved_and_recovered(self):
        spec = _spec()
        dspec, watch, att = _failed_chain(retryable=False)
        dead = _audit(dspec, watch, list(att.chain))
        first = observe_delivery_audit(spec, dead, T)
        second = observe_delivery_audit(
            spec, _audit(), T + 60, first.receipt)
        self.assertIn("finding_resolved", _names(second))
        self.assertIn("recovered", _names(second))
        self.assertTrue(second.ok, second.as_dict())

    def test_fixture_as_live_critical_every_poll(self):
        spec = _spec()
        dspec, watch, chain = _acked_chain(mode="fixture")
        forged = copy.deepcopy(chain)
        forged[-1]["live"] = True
        forged[-1]["proof_level"] = "received"
        forged[-1] = _reseal(forged[-1])
        audit = _audit(dspec, watch, forged)
        first = observe_delivery_audit(spec, audit, T)
        self.assertEqual(first.outcome, "alert")
        fixture = [e for e in first.events
                   if e["event"] == "fixture_as_live"][0]
        self.assertEqual(fixture["severity"], "critical")
        self.assertTrue(fixture["alert"])
        # honest fixture ack is not fixture-as-live, and
        # never raises the live ack rate
        honest = _audit(*_acked_chain(mode="fixture")[:2],
                        _acked_chain(mode="fixture")[2])
        watched = observe_delivery_audit(spec, honest, T)
        self.assertNotIn("fixture_as_live", _names(watched))
        self.assertEqual(
            watched.receipt["snapshot"]["ack_rate"], 0.0)
        self.assertEqual(
            watched.receipt["snapshot"]["counts"]
            ["fixture_acked"], 1)

    def test_ack_rate_floor_breach_at_baseline(self):
        spec = _spec(ack_rate_floor=0.5)
        dspec, watch, att = _failed_chain(retryable=False)
        audit = _audit(dspec, watch, list(att.chain))
        result = observe_delivery_audit(spec, audit, T)
        self.assertIn("ack_rate_drop", _names(result))
        drop = [e for e in result.events
                if e["event"] == "ack_rate_drop"][0]
        self.assertEqual(drop["detail"]["triggers_named"],
                         ["ack_rate_floor"])

    def test_below_severity_new_finding_named_not_fired(self):
        spec = _spec(new_finding_severities=["critical"])
        first = observe_delivery_audit(spec, _audit(), T)
        dspec, watch, att = _failed_chain(retryable=False)
        dead = _audit(dspec, watch, list(att.chain))
        second = observe_delivery_audit(
            spec, dead, T + 60, first.receipt)
        self.assertNotIn("new_finding", _names(second))
        self.assertIn(
            "dead_letter_unresolved",
            second.receipt["below_threshold"]
            ["new_findings_below_severity_named"])

    def test_suppressed_event_recorded_not_silent(self):
        spec = _spec(events_enabled=["baseline", "no_change"])
        dspec, watch, chain = _acked_chain(mode="fixture")
        forged = copy.deepcopy(chain)
        forged[-1]["live"] = True
        forged[-1] = _reseal(forged[-1])
        result = observe_delivery_audit(
            spec, _audit(dspec, watch, forged), T)
        fixture = [e for e in result.events
                   if e["event"] == "fixture_as_live"][0]
        self.assertFalse(fixture["alert"])
        self.assertEqual(result.outcome, "ok")

    def test_rung_down_carries_snapshot_then_recovers(self):
        spec, audit = _spec(), _audit()
        first = observe_delivery_audit(spec, audit, T)
        tampered = copy.deepcopy(audit)
        tampered["verdict"] = "attention"
        rung = observe_delivery_audit(
            spec, tampered, T + 60, first.receipt)
        self.assertEqual(_names(rung), ["rung_down"])
        self.assertEqual(rung.outcome, "alert")
        self.assertIsNone(rung.receipt["snapshot"])
        self.assertEqual(
            rung.receipt["carried_snapshot"]
            ["audit_receipt_sha256"],
            audit["receipt_sha256"])
        self.assertNotIn("no_change", _names(rung))
        back = observe_delivery_audit(
            spec, audit, T + 120, rung.receipt)
        self.assertIn("recovered", _names(back))

    def test_delivery_spec_binding_mismatch_rung_down(self):
        dspec, watch, chain = _acked_chain()
        spec = _spec(delivery_spec_sha256="0" * 64)
        result = observe_delivery_audit(
            spec, _audit(dspec, watch, chain), T)
        self.assertEqual(_names(result), ["rung_down"])
        self.assertEqual(result.receipt["rung_error"],
                         "delivery_spec_mismatch_named")
        bound = _spec(
            delivery_spec_sha256=dspec["spec_sha256"])
        ok = observe_delivery_audit(
            bound, _audit(dspec, watch, chain), T)
        self.assertEqual(_names(ok), ["baseline"])

    def test_chain_derivation_matches_supplied_audit(self):
        spec = _spec()
        dspec, watch, chain = _acked_chain()
        derived = observe_delivery_chain_audit(
            spec, dspec, chain, T, watch_receipt=watch,
            as_of=NOW + 20)
        supplied = observe_delivery_audit(
            spec, _audit(dspec, watch, chain), T)
        self.assertEqual(_names(derived), ["baseline"])
        self.assertEqual(
            derived.receipt["snapshot"],
            supplied.receipt["snapshot"])
        self.assertEqual(derived.receipt["current_source"],
                         "derived_from_delivery_chain")

    def test_chain_derivation_blocked_is_rung_down(self):
        spec = _spec()
        dspec, watch, chain = _acked_chain()
        result = observe_delivery_chain_audit(
            spec, dspec, chain * 200, T,
            watch_receipt=watch)
        self.assertEqual(_names(result), ["rung_down"])
        self.assertIn("audit_derivation_failed_named",
                      result.receipt["rung_error"])


class StateStrictnessTests(unittest.TestCase):
    def test_tampered_previous_refuses_state_unchanged(self):
        spec, audit = _spec(), _audit()
        first = observe_delivery_audit(spec, audit, T)
        tampered = copy.deepcopy(first.receipt)
        tampered["outcome"] = "alert"
        result = observe_delivery_audit(
            spec, audit, T + 60, tampered)
        self.assertEqual(result.outcome, "blocked")
        self.assertIn("prev_receipt_hash_mismatch",
                      result.blockers)
        self.assertEqual(result.receipt, tampered)
        self.assertFalse(result.state_advanced)

    def test_rehashed_inconsistent_previous_refuses(self):
        spec, audit = _spec(), _audit()
        dspec, watch, att = _failed_chain(retryable=False)
        dead = _audit(dspec, watch, list(att.chain))
        first = observe_delivery_audit(spec, dead, T)
        forged = copy.deepcopy(first.receipt)
        forged["snapshot"]["verdict"] = "clean"
        forged["snapshot"]["valid"] = True
        forged = _reseal_receipt(forged)
        result = observe_delivery_audit(
            spec, audit, T + 60, forged)
        self.assertEqual(result.outcome, "blocked")
        self.assertIn("prev_receipt_snapshot_invalid",
                      result.blockers)

    def test_wrong_spec_and_clock_regression_refuse(self):
        spec, audit = _spec(), _audit()
        first = observe_delivery_audit(spec, audit, T)
        other = _spec(ack_rate_floor=0.9)
        result = observe_delivery_audit(
            other, audit, T + 60, first.receipt)
        self.assertIn("prev_receipt_spec_mismatch",
                      result.blockers)
        regressed = observe_delivery_audit(
            spec, audit, T - 1, first.receipt)
        self.assertIn("watch_clock_regression",
                      regressed.blockers)

    def test_secret_refused_without_echo_or_advance(self):
        spec, audit = _spec(), _audit()
        first = observe_delivery_audit(spec, audit, T)
        poisoned = copy.deepcopy(audit)
        poisoned["finding_codes"] = [
            "token=" + "supersecretvalue123"]
        result = observe_delivery_audit(
            spec, poisoned, T + 60, first.receipt)
        self.assertEqual(result.outcome, "blocked")
        self.assertEqual(result.receipt, first.receipt)
        for surface in (json.dumps(result.as_dict()),
                        render_watch_result(result)):
            self.assertNotIn("supersecretvalue123", surface)

    def test_import_export_strict(self):
        spec, audit = _spec(), _audit()
        first = observe_delivery_audit(spec, audit, T)
        exported = export_watch_receipt_json(first.receipt)
        self.assertIsNotNone(exported)
        imported = import_watch_receipt(exported)
        self.assertTrue(imported.ok, imported.blockers)
        self.assertEqual(imported.receipt, first.receipt)
        dup = import_watch_receipt(
            '{"kind": "a", "kind": "b"}')
        self.assertFalse(dup.ok)
        self.assertIn("import_duplicate_json_keys",
                      dup.blockers)
        spec_imported = import_watch_spec(
            json.dumps(spec))
        self.assertTrue(spec_imported.ok)


class VerifyTests(unittest.TestCase):
    def test_verify_rederives_field_by_field(self):
        spec, audit = _spec(), _audit()
        first = observe_delivery_audit(spec, audit, T)
        second = observe_delivery_audit(
            spec, audit, T + 60, first.receipt)
        verdict = verify_delivery_audit_watch_receipt(
            spec, audit, second.receipt, first.receipt)
        self.assertTrue(verdict.ok, verdict.blockers)
        self.assertEqual(verdict.events, ("no_change",))

    def test_rehashed_forgery_refuses_by_field(self):
        spec = _spec()
        first = observe_delivery_audit(spec, _audit(), T)
        dspec, watch, att = _failed_chain(retryable=False)
        dead = _audit(dspec, watch, list(att.chain))
        second = observe_delivery_audit(
            spec, dead, T + 60, first.receipt)
        forged = copy.deepcopy(second.receipt)
        forged["events"] = [{
            "event": "no_change", "severity": "info",
            "alert": False, "detail": {}}]
        forged["outcome"] = "ok"
        forged = _reseal_receipt(forged)
        verdict = verify_delivery_audit_watch_receipt(
            spec, dead, forged, first.receipt)
        self.assertFalse(verdict.ok)
        self.assertTrue(any(
            b.startswith("watch_receipt_mismatch:")
            for b in verdict.blockers), verdict.blockers)

    def test_verify_chain_linkage_and_clock(self):
        spec, audit = _spec(), _audit()
        first = observe_delivery_audit(spec, audit, T)
        second = observe_delivery_audit(
            spec, audit, T + 60, first.receipt)
        verdict = verify_delivery_audit_watch_chain(
            spec, [first.receipt, second.receipt])
        self.assertTrue(verdict.ok, verdict.blockers)
        broken = verify_delivery_audit_watch_chain(
            spec, [second.receipt, first.receipt])
        self.assertFalse(broken.ok)
        self.assertIn("watch_chain_sequence_broken",
                      broken.blockers)

    def test_verify_chain_derived_receipt(self):
        spec = _spec()
        dspec, watch, chain = _acked_chain()
        result = observe_delivery_chain_audit(
            spec, dspec, chain, T, watch_receipt=watch,
            as_of=NOW + 20)
        verdict = verify_delivery_audit_watch_chain_receipt(
            spec, dspec, chain, result.receipt,
            watch_receipt=watch, as_of=NOW + 20)
        self.assertTrue(verdict.ok, verdict.blockers)


class CliAndDocsTests(unittest.TestCase):
    def test_cli_watch_and_verify_only(self):
        spec, audit = _spec(), _audit()
        with tempfile.TemporaryDirectory() as tmp:
            paths = {}
            for name, payload in (("spec", spec),
                                  ("audit", audit)):
                path = os.path.join(tmp, name + ".json")
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump(payload, fh)
                paths[name] = path
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main([
                    "--spec-json", paths["spec"],
                    "--audit-receipt-json", paths["audit"],
                    "--observed-at", str(T), "--json"])
            self.assertEqual(code, 0, out.getvalue())
            receipt = json.loads(out.getvalue())["receipt"]
            receipt_path = os.path.join(tmp, "receipt.json")
            with open(receipt_path, "w",
                      encoding="utf-8") as fh:
                json.dump(receipt, fh)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main([
                    "--spec-json", paths["spec"],
                    "--audit-receipt-json", paths["audit"],
                    "--verify-receipt-json", receipt_path])
            self.assertEqual(code, 0, out.getvalue())
            self.assertIn("verify_ok=true", out.getvalue())
            for flag in ("--send", "--write", "--out",
                         "--apply", "--plan", "--make-spec"):
                with self.assertRaises(SystemExit):
                    with contextlib.redirect_stderr(
                            io.StringIO()):
                        main(["--spec-json", paths["spec"],
                              flag])

    def test_render_names_honesty_bounds(self):
        result = observe_delivery_audit(_spec(), _audit(), T)
        rendered = render_watch_result(result)
        for line in (
                "delivery=receipt_only_no_external_send",
                "external_send=false",
                "ack_means_fixed=false",
                "fixture_never_live=true",
                "real_census_written=false",
                "ceiling_raised=false",
                "hash_honesty=unkeyed_sha256_"
                "consistency_not_authenticity"):
            self.assertIn(line, rendered)

    def test_docs_and_gate_wiring(self):
        import pathlib
        docs = pathlib.Path(
            "docs/CEILING_PIN_AUDIT_WATCH_DELIVERY_AUDIT_"
            "WATCH.md").read_bytes()
        self.assertGreater(len(docs), 10_000)
        self.assertIn(b"CI-unproven", docs)
        self.assertIn(b"1187", docs)
        for name in ("README.md", "docs/SUITE_RUNTIME.md",
                     "ARCHITECTURE.md"):
            self.assertGreater(
                len(pathlib.Path(name).read_bytes()), 10_000,
                name)
        for workflow in (".github/workflows/measurement.yml",
                         ".github/workflows/"
                         "shared-measurement.yml"):
            text = pathlib.Path(workflow).read_text()
            self.assertIn(
                "test_ceiling_pin_audit_watch_delivery_"
                "audit_watch.py", text)


if __name__ == "__main__":
    unittest.main()
