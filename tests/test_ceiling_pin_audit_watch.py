"""Ceiling-pin audit watch: named events over the audit-trail ledger.

Stacked on PR #135's ledger. These tests prove the watch spec is
sealed and threshold-checked, the caller-owned previous receipt is
hash-verified before it is trusted (tampered/rehashed/wrong-spec/
clock-regressed state blocks and returns unchanged), all eight
events derive by name (baseline, no_change, new_entry with burst
threshold, replay_attempt, tamper_detected, chain_break,
stale_trail from last advance, recovered), last-good state never
moves backward, delivery is receipt-only with no external send,
verify re-derives field-by-field, and the CLI is read-only — no
--send/--apply/--write/--out, census byte-identical.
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

from nomorals.tools.ceiling_pin_audit_trail import (
    append_audit_receipt,
    genesis_ledger,
)
from nomorals.tools.ceiling_pin_audit_watch import (
    EVENTS,
    export_watch_receipt_json,
    import_watch_receipt,
    import_watch_spec,
    is_known_watch_blocker,
    main,
    make_watch_spec,
    observe_ledger,
    render_watch_result,
    verify_watch_chain,
    verify_watch_receipt,
    verify_watch_spec,
)
from tests.test_ceiling_pin_audit import _audit, _census_full, _receipt
from tests.test_ceiling_pin_audit_trail import (
    _audit_one,
    _audit_two,
    _ledger_two,
    _reseal,
)

T0 = 1_767_225_600


def _spec(**kwargs):
    kwargs.setdefault("stale_after_seconds", 3600)
    kwargs.setdefault("burst_new_entries", 10)
    result = make_watch_spec("ceiling-pin", **kwargs)
    assert result.ok, result.blockers
    return result.spec


def _ledger_one():
    result = append_audit_receipt(genesis_ledger().ledger,
                                  _audit_one())
    assert result.ok, result.blockers
    return result.ledger


def _baseline(spec=None, ledger=None, at=T0):
    result = observe_ledger(spec or _spec(),
                            ledger or _ledger_one(), at)
    assert result.ok, result.blockers
    return result


def _reseal_receipt(body):
    body = {k: v for k, v in body.items()
            if k != "receipt_sha256"}
    canonical = json.dumps(body, sort_keys=True,
                           separators=(",", ":")).encode()
    body["receipt_sha256"] = hashlib.sha256(canonical).hexdigest()
    return body


def _names(result):
    return [e["event"] for e in result.events]


class CeilingPinAuditWatchTests(unittest.TestCase):
    def test_spec_mints_sealed_with_all_events(self):
        spec = _spec()
        self.assertEqual(verify_watch_spec(spec), ())
        self.assertEqual(spec["events_enabled"], list(EVENTS))
        self.assertEqual(spec["thresholds"],
                         {"stale_after_seconds": 3600,
                          "burst_new_entries": 10})
        self.assertFalse(spec["honesty"]["external_send"])

    def test_spec_refuses_bad_id_plan_thresholds_events(self):
        bad = make_watch_spec("Bad Id!", plan_sha256="nope",
                              stale_after_seconds=0,
                              burst_new_entries=-1,
                              events_enabled=["explosion"])
        self.assertFalse(bad.ok)
        for blocker in ("spec_watch_id_malformed",
                        "spec_plan_malformed",
                        "spec_threshold_invalid:stale_after_seconds",
                        "spec_threshold_invalid:burst_new_entries",
                        "spec_events_enabled_invalid"):
            self.assertIn(blocker, bad.blockers)

    def test_spec_tamper_and_rehash_honesty_strip_refuse(self):
        spec = _spec()
        edited = copy.deepcopy(spec)
        edited["thresholds"]["stale_after_seconds"] = 999999
        self.assertIn("spec_hash_mismatch",
                      verify_watch_spec(edited))
        stripped = copy.deepcopy(spec)
        stripped["honesty"]["external_send"] = True
        body = {k: v for k, v in stripped.items()
                if k != "spec_sha256"}
        stripped["spec_sha256"] = hashlib.sha256(json.dumps(
            body, sort_keys=True,
            separators=(",", ":")).encode()).hexdigest()
        self.assertIn("spec_honesty_mismatch",
                      verify_watch_spec(stripped))

    def test_baseline_event_and_receipt_shape(self):
        result = _baseline()
        self.assertEqual(_names(result), ["baseline"])
        receipt = result.receipt
        self.assertEqual(receipt["sequence"], 1)
        self.assertIsNone(receipt["prev_receipt_sha256"])
        self.assertEqual(receipt["last_good_length"], 1)
        self.assertEqual(receipt["outcome"], "ok")
        self.assertTrue(result.state_advanced)
        self.assertEqual(receipt["delivery"]["mode"],
                         "receipt_only")
        self.assertFalse(receipt["delivery"]["external_send"])
        self.assertFalse(receipt["delivery"]
                         ["delivered_by_organ"])

    def test_no_change_event(self):
        spec = _spec()
        first = _baseline(spec)
        second = observe_ledger(spec, _ledger_one(), T0 + 60,
                                first.receipt)
        self.assertTrue(second.ok, second.blockers)
        self.assertEqual(_names(second), ["no_change"])
        self.assertEqual(second.receipt["sequence"], 2)
        self.assertEqual(second.receipt["prev_receipt_sha256"],
                         first.receipt["receipt_sha256"])
        self.assertFalse(second.state_advanced)

    def test_new_entry_event_names_sequences(self):
        spec = _spec()
        first = _baseline(spec)
        second = observe_ledger(spec, _ledger_two(), T0 + 60,
                                first.receipt)
        self.assertTrue(second.ok, second.blockers)
        self.assertEqual(_names(second), ["new_entry"])
        detail = second.events[0]["detail"]
        self.assertEqual(detail["new_entries"], 1)
        self.assertEqual(detail["sequences"], [2])
        self.assertFalse(detail["burst_threshold_exceeded"])
        self.assertEqual(second.receipt["last_good_length"], 2)
        self.assertTrue(second.state_advanced)

    def test_burst_threshold_escalates_new_entry_to_alert(self):
        spec = _spec(burst_new_entries=1)
        first = _baseline(spec)
        second = observe_ledger(spec, _ledger_two(), T0 + 60,
                                first.receipt)
        self.assertEqual(_names(second), ["new_entry"])
        self.assertEqual(second.events[0]["severity"], "warning")
        self.assertTrue(second.events[0]["alert"])
        self.assertEqual(second.outcome, "alert")
        self.assertFalse(second.ok)
        self.assertTrue(second.events[0]["detail"]
                        ["burst_threshold_exceeded"])

    def test_stale_trail_measured_from_last_advance(self):
        spec = _spec(stale_after_seconds=3600)
        first = _baseline(spec)
        # Frequent looks do not reset the stale clock.
        look = observe_ledger(spec, _ledger_one(), T0 + 1800,
                              first.receipt)
        self.assertEqual(_names(look), ["no_change"])
        stale = observe_ledger(spec, _ledger_one(), T0 + 3600,
                               look.receipt)
        self.assertEqual(_names(stale),
                         ["no_change", "stale_trail"])
        self.assertEqual(stale.outcome, "alert")
        detail = stale.events[1]["detail"]
        self.assertEqual(detail["seconds_since_advance"], 3600)

    def test_recovered_after_stale_on_new_entry(self):
        spec = _spec(stale_after_seconds=60)
        first = _baseline(spec)
        stale = observe_ledger(spec, _ledger_one(), T0 + 60,
                               first.receipt)
        self.assertEqual(stale.outcome, "alert")
        healed = observe_ledger(spec, _ledger_two(), T0 + 120,
                                stale.receipt)
        self.assertEqual(_names(healed),
                         ["new_entry", "recovered"])
        self.assertTrue(healed.ok)

    def test_replay_attempt_on_rollback_to_seen_ledger(self):
        spec = _spec()
        first = _baseline(spec)
        second = observe_ledger(spec, _ledger_two(), T0 + 60,
                                first.receipt)
        replay = observe_ledger(spec, _ledger_one(), T0 + 120,
                                second.receipt)
        self.assertIn("replay_attempt", _names(replay))
        self.assertEqual(replay.outcome, "alert")
        self.assertTrue(replay.events[0]["detail"]
                        ["previously_seen"])
        # Last-good state does not move backward for a replay.
        self.assertEqual(replay.receipt["last_good_length"], 2)
        self.assertFalse(replay.state_advanced)

    def test_tamper_detected_on_envelope_edit(self):
        spec = _spec()
        first = _baseline(spec, _ledger_two())
        tampered = copy.deepcopy(_ledger_two())
        tampered["length"] = 1
        result = observe_ledger(spec, tampered, T0 + 60,
                                first.receipt)
        self.assertEqual(_names(result), ["tamper_detected"])
        self.assertEqual(result.outcome, "alert")
        self.assertIn("ledger_hash_mismatch", result.blockers)
        self.assertEqual(result.receipt["last_good_length"], 2)
        self.assertFalse(result.receipt["ledger_ok"])

    def test_chain_break_on_reordered_resealed_entries(self):
        spec = _spec()
        first = _baseline(spec, _ledger_two())
        broken = copy.deepcopy(_ledger_two())
        broken["entries"] = list(reversed(broken["entries"]))
        broken["head_audit_sha256"] = \
            broken["entries"][-1]["audit_sha256"]
        broken = _reseal(broken)
        result = observe_ledger(spec, broken, T0 + 60,
                                first.receipt)
        self.assertIn("chain_break", _names(result))
        self.assertEqual(result.outcome, "alert")
        self.assertEqual(result.receipt["last_good_length"], 2)

    def test_chain_break_on_rewritten_valid_history(self):
        spec = _spec()
        first = _baseline(spec)
        drifted = _census_full().replace('"unknown": 9',
                                         '"unknown": 8')
        alt_first = _audit(receipt=_receipt(census=drifted),
                           census=drifted).as_dict()
        alt = append_audit_receipt(genesis_ledger().ledger,
                                   alt_first)
        self.assertTrue(alt.ok, alt.blockers)
        result = observe_ledger(spec, alt.ledger, T0 + 60,
                                first.receipt)
        self.assertEqual(_names(result), ["chain_break"])
        self.assertEqual(result.events[0]["detail"]["reason"],
                         "history_rewritten")
        self.assertEqual(result.receipt["last_good_length"], 1)

    def test_recovered_after_tamper_with_last_good_ledger(self):
        spec = _spec()
        first = _baseline(spec, _ledger_two())
        tampered = copy.deepcopy(_ledger_two())
        tampered["length"] = 99
        alerted = observe_ledger(spec, tampered, T0 + 60,
                                 first.receipt)
        self.assertEqual(alerted.outcome, "alert")
        healed = observe_ledger(spec, _ledger_two(), T0 + 120,
                                alerted.receipt)
        self.assertEqual(_names(healed),
                         ["no_change", "recovered"])
        self.assertTrue(healed.ok)

    def test_baseline_on_broken_ledger_alerts_without_state(self):
        tampered = copy.deepcopy(_ledger_one())
        tampered["length"] = 5
        result = observe_ledger(_spec(), tampered, T0)
        self.assertIn("tamper_detected", _names(result))
        self.assertEqual(result.receipt["last_good_length"], 0)
        self.assertIsNone(result.receipt["last_good_ledger_sha256"])

    def test_plan_mismatch_is_tamper(self):
        plan = _audit_one()["plan_sha256"]
        other = hashlib.sha256(b"other-plan").hexdigest()
        spec = _spec(plan_sha256=other)
        result = observe_ledger(spec, _ledger_one(), T0)
        self.assertIn("tamper_detected", _names(result))
        self.assertIn("watch_plan_mismatch", result.blockers)
        bound = _spec(plan_sha256=plan)
        self.assertTrue(observe_ledger(
            bound, _ledger_one(), T0).ok)

    def test_suppressed_event_recorded_but_not_alerting(self):
        spec = _spec(events_enabled=["baseline", "new_entry"])
        first = _baseline(spec, _ledger_two())
        tampered = copy.deepcopy(_ledger_two())
        tampered["length"] = 1
        result = observe_ledger(spec, tampered, T0 + 60,
                                first.receipt)
        self.assertEqual(_names(result), ["tamper_detected"])
        self.assertFalse(result.events[0]["alert"])
        self.assertEqual(result.outcome, "ok")
        self.assertFalse(result.receipt["ledger_ok"])
        self.assertIn("ledger_hash_mismatch", result.blockers)

    def test_tampered_previous_receipt_blocks_unchanged(self):
        spec = _spec()
        first = _baseline(spec)
        forged = copy.deepcopy(first.receipt)
        forged["last_good_length"] = 0
        result = observe_ledger(spec, _ledger_two(), T0 + 60,
                                forged)
        self.assertEqual(result.outcome, "blocked")
        self.assertIn("prev_receipt_hash_mismatch",
                      result.blockers)
        self.assertEqual(result.receipt, forged)
        self.assertFalse(result.state_advanced)

    def test_rehashed_previous_state_lie_still_blocks(self):
        spec = _spec()
        first = _baseline(spec)
        forged = copy.deepcopy(first.receipt)
        forged["entry_audit_sha256s"] = []
        forged = _reseal_receipt(forged)
        result = observe_ledger(spec, _ledger_two(), T0 + 60,
                                forged)
        self.assertEqual(result.outcome, "blocked")
        self.assertIn("prev_receipt_state_invalid",
                      result.blockers)

    def test_wrong_spec_previous_receipt_blocks(self):
        first = _baseline(_spec())
        other = _spec(stale_after_seconds=7200)
        result = observe_ledger(other, _ledger_one(), T0 + 60,
                                first.receipt)
        self.assertEqual(result.outcome, "blocked")
        self.assertIn("prev_receipt_spec_mismatch",
                      result.blockers)

    def test_clock_regression_and_bad_observed_at_block(self):
        spec = _spec()
        first = _baseline(spec)
        back = observe_ledger(spec, _ledger_one(), T0 - 1,
                              first.receipt)
        self.assertEqual(back.outcome, "blocked")
        self.assertIn("watch_clock_regression", back.blockers)
        self.assertEqual(back.receipt, first.receipt)
        for bad_at in (None, -1, True, "now", 1.5):
            result = observe_ledger(spec, _ledger_one(), bad_at)
            self.assertEqual(result.outcome, "blocked")
            self.assertIn("observed_at_invalid", result.blockers)

    def test_observe_never_mutates_inputs(self):
        spec = _spec()
        first = _baseline(spec)
        ledger = _ledger_two()
        snapshots = copy.deepcopy((spec, ledger, first.receipt))
        observe_ledger(spec, ledger, T0 + 60, first.receipt)
        self.assertEqual((spec, ledger, first.receipt), snapshots)

    def test_verify_receipt_rederives_genuine(self):
        spec = _spec()
        first = _baseline(spec)
        second = observe_ledger(spec, _ledger_two(), T0 + 60,
                                first.receipt)
        verdict = verify_watch_receipt(spec, _ledger_two(),
                                       second.receipt,
                                       first.receipt)
        self.assertTrue(verdict.ok, verdict.blockers)
        self.assertEqual(verdict.events, ("new_entry",))

    def test_verify_receipt_refuses_rehashed_softened_events(self):
        spec = _spec()
        first = _baseline(spec, _ledger_two())
        tampered = copy.deepcopy(_ledger_two())
        tampered["length"] = 1
        alerted = observe_ledger(spec, tampered, T0 + 60,
                                 first.receipt)
        forged = copy.deepcopy(alerted.receipt)
        forged["events"] = [{"event": "no_change",
                             "severity": "info", "alert": False,
                             "detail": {}}]
        forged["outcome"] = "ok"
        forged = _reseal_receipt(forged)
        verdict = verify_watch_receipt(spec, tampered, forged,
                                       first.receipt)
        self.assertFalse(verdict.ok)
        self.assertIn("watch_receipt_mismatch:events",
                      verdict.blockers)
        self.assertIn("watch_receipt_mismatch:outcome",
                      verdict.blockers)

    def test_verify_receipt_refuses_invented_delivery(self):
        spec = _spec()
        first = _baseline(spec)
        forged = copy.deepcopy(first.receipt)
        forged["delivery"] = {"mode": "webhook",
                              "external_send": True,
                              "delivered_by_organ": True,
                              "channel": "https://example.invalid",
                              "caller_must_deliver": False}
        forged = _reseal_receipt(forged)
        verdict = verify_watch_receipt(spec, _ledger_one(), forged)
        self.assertFalse(verdict.ok)
        self.assertIn("receipt_delivery_mismatch",
                      verdict.blockers)

    def test_verify_chain_linkage_sequence_and_tamper(self):
        spec = _spec()
        first = _baseline(spec)
        second = observe_ledger(spec, _ledger_two(), T0 + 60,
                                first.receipt)
        third = observe_ledger(spec, _ledger_two(), T0 + 120,
                               second.receipt)
        chain = [first.receipt, second.receipt, third.receipt]
        verdict = verify_watch_chain(spec, chain)
        self.assertTrue(verdict.ok, verdict.blockers)
        self.assertEqual(verdict.events,
                         ("baseline", "new_entry", "no_change"))
        swapped = [second.receipt, first.receipt, third.receipt]
        broken = verify_watch_chain(spec, swapped)
        self.assertFalse(broken.ok)
        self.assertIn("watch_chain_sequence_broken",
                      broken.blockers)
        self.assertIn("watch_chain_broken_linkage",
                      broken.blockers)
        forged = copy.deepcopy(chain)
        forged[1]["outcome"] = "alert"
        tampered = verify_watch_chain(spec, forged)
        self.assertIn("watch_chain_hash_mismatch",
                      tampered.blockers)

    def test_export_import_receipt_round_trip_and_dup_keys(self):
        first = _baseline()
        payload = export_watch_receipt_json(first.receipt)
        self.assertIsNotNone(payload)
        imported = import_watch_receipt(payload)
        self.assertTrue(imported.ok, imported.blockers)
        self.assertEqual(imported.receipt, first.receipt)
        dup = '{"version": 1, "version": 1}'
        refused = import_watch_receipt(dup)
        self.assertIn("import_duplicate_json_keys",
                      refused.blockers)
        self.assertIn("import_not_json",
                      import_watch_receipt("nope").blockers)
        self.assertIn("import_not_an_object",
                      import_watch_receipt("[1]").blockers)
        self.assertIsNone(export_watch_receipt_json({"x": 1}))

    def test_import_spec_round_trip_and_tamper(self):
        spec = _spec()
        imported = import_watch_spec(json.dumps(spec))
        self.assertTrue(imported.ok, imported.blockers)
        self.assertEqual(imported.spec, spec)
        edited = copy.deepcopy(spec)
        edited["watch_id"] = "other-watch"
        refused = import_watch_spec(json.dumps(edited))
        self.assertFalse(refused.ok)
        self.assertIn("spec_hash_mismatch", refused.blockers)

    def test_all_blockers_known_vocabulary(self):
        spec = _spec()
        results = [
            observe_ledger(None, _ledger_one(), T0),
            observe_ledger(spec, None, T0),
            observe_ledger(spec, _ledger_one(), "bad"),
            observe_ledger(_spec(plan_sha256="0" * 64),
                           _ledger_one(), T0),
        ]
        for result in results:
            for blocker in result.blockers:
                self.assertTrue(is_known_watch_blocker(blocker),
                                blocker)
        self.assertFalse(is_known_watch_blocker("invented"))
        self.assertFalse(is_known_watch_blocker(None))

    def test_render_names_honesty_and_no_send(self):
        rendered = render_watch_result(_baseline())
        self.assertIn("event=baseline", rendered)
        self.assertIn("unkeyed_sha256_consistency_not_authenticity",
                      rendered)
        self.assertIn("delivery=receipt_only_no_external_send",
                      rendered)
        self.assertIn("external_send=false", rendered)
        self.assertIn("persisted_by_organ=false", rendered)

    def test_cli_make_spec_observe_verify_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            def write(name, payload):
                path = os.path.join(tmp, name)
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(payload if isinstance(payload, str)
                             else json.dumps(payload))
                return path

            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(["--make-spec", "--watch-id",
                             "ceiling-pin", "--json"])
            self.assertEqual(code, 0)
            spec = json.loads(out.getvalue())["spec"]
            spec_path = write("spec.json", spec)
            ledger_path = write("ledger.json", _ledger_one())
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(["--spec-json", spec_path,
                             "--ledger-json", ledger_path,
                             "--observed-at", str(T0), "--json"])
            self.assertEqual(code, 0)
            receipt = json.loads(out.getvalue())["receipt"]
            receipt_path = write("receipt.json", receipt)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(["--spec-json", spec_path,
                             "--ledger-json", ledger_path,
                             "--verify-receipt-json", receipt_path])
            self.assertEqual(code, 0)
            self.assertIn("verify_ok=true", out.getvalue())

    def test_cli_alert_exit_two_and_no_send_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec_path = os.path.join(tmp, "spec.json")
            ledger_path = os.path.join(tmp, "ledger.json")
            with open(spec_path, "w", encoding="utf-8") as fh:
                json.dump(_spec(), fh)
            tampered = copy.deepcopy(_ledger_one())
            tampered["length"] = 7
            with open(ledger_path, "w", encoding="utf-8") as fh:
                json.dump(tampered, fh)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(["--spec-json", spec_path,
                             "--ledger-json", ledger_path,
                             "--observed-at", str(T0)])
            self.assertEqual(code, 2)
            self.assertIn("event=tamper_detected", out.getvalue())
            for flag in ("--send", "--apply", "--write", "--out"):
                with self.assertRaises(SystemExit) as caught:
                    with contextlib.redirect_stderr(io.StringIO()):
                        main([flag])
                self.assertEqual(caught.exception.code, 2)

    def test_cli_never_writes_census(self):
        census = os.path.join(os.path.dirname(__file__),
                              "registry_census.py")
        with open(census, "rb") as fh:
            before = fh.read()
        with contextlib.redirect_stdout(io.StringIO()):
            main(["--make-spec", "--json"])
        with open(census, "rb") as fh:
            self.assertEqual(fh.read(), before)


if __name__ == "__main__":
    unittest.main()
