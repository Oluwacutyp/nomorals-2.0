"""Ceiling-pin delivery audit-watch delivery audit-watch
delivery audit-watch delivery audit-watch delivery
audit-watch delivery audit-watch delivery audit-watch
(stacked on PR #685).

Proves audit-watch + verify over PR #685 audit receipts:
sealed thresholds, previous receipt hash-verified strict,
nine closed events, current audit supplied or re-derived,
recipient-breach/payload-count/count-total and every
count-total delta naming level (including the newest
count-total-delta-delta-delta-delta naming) bounded by
receipts and watched as int-or-null below-threshold
movement never zero-filled, fixture-as-live and
ack-as-fixed critical, ack/watch/audit never fixed,
secret refusal un-echoed, CLI watch/verify only,
receipt-only no external send, census 1187 ceiling None
baseline 16/171.
"""
from __future__ import annotations
import contextlib, copy, hashlib, io, json, os, pathlib, tempfile, unittest
from nomorals.tools.ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery import attempt_delivery, plan_delivery
from nomorals.tools.ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit import audit_delivery_chain
from nomorals.tools.scp_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch import (
    EVENTS, WATCH_BLOCKERS, export_watch_receipt_json,
    import_watch_receipt, import_watch_spec,
    is_known_watch_blocker, main,
    make_delivery_audit_watch_spec, observe_delivery_audit,
    observe_delivery_chain_audit, render_watch_result,
    verify_delivery_audit_watch_chain,
    verify_delivery_audit_watch_chain_receipt,
    verify_delivery_audit_watch_receipt,
    verify_delivery_audit_watch_spec)
from tests.test_ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch import NOW
from tests.test_ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery import RECIPIENT, _planned
SECRET = "api_key=" + "x" * 24
DELTA_COUNTS = ("count_delta_named",
                "count_total_delta_named",
                "count_total_delta_delta_named",
                "count_total_delta_delta_delta_named",
                "count_total_delta_delta_delta_delta_named")
BELOW_DELTAS = tuple(c + "_delta_named" for c in DELTA_COUNTS)


def _reseal(body, field):
    body = {k: v for k, v in body.items() if k != field}
    body[field] = hashlib.sha256(json.dumps(
        body, sort_keys=True,
        separators=(",", ":")).encode()).hexdigest()
    return body


def _acked():
    spec, watch, planned = _planned()
    done = attempt_delivery(
        spec, watch, planned.chain,
        sender=lambda env: {"status": "acked",
                            "proof": "received",
                            "ack_ref": "ack-1"},
        authorize=True, now=NOW + 21)
    assert done.outcome == "acked", done.blockers
    return spec, watch, list(done.chain)


def _audit():
    spec, watch, chain = _acked()
    r = audit_delivery_chain(spec, chain,
                             watch_receipt=watch, now=NOW + 22)
    assert r.ok and r.valid, (r.blockers, r.findings)
    return spec, watch, chain, r.audit


def _spec(**kw):
    r = make_delivery_audit_watch_spec("scp685-watch", **kw)
    assert r.ok, r.blockers
    return r.spec


def _names(r):
    return [e["event"] for e in r.events]


def _forged_audit(code, severity="critical"):
    _s, _w, _c, audit = _audit()
    audit = copy.deepcopy(audit)
    audit["finding_codes"] = sorted(
        set(audit["finding_codes"]) | {code})
    audit["severity_counts"][severity] += 1
    audit["verdict"] = ("invalid" if severity == "critical"
                        else "attention")
    audit["valid"] = False
    return _reseal(audit, "audit_sha256")


class BaselineWatchTests(unittest.TestCase):
    def test_baseline_receipt_only_honesty(self):
        _s, _w, _c, audit = _audit()
        r = observe_delivery_audit(_spec(), audit,
                                   observed_at=NOW + 30)
        self.assertTrue(r.ok, r.blockers)
        self.assertEqual(_names(r), ["baseline"])
        rec = r.receipt
        self.assertEqual(rec["delivery"]["mode"],
                         "receipt_only")
        self.assertFalse(rec["delivery"]["external_send"])
        h = rec["honesty"]
        self.assertFalse(h["ack_means_fixed"])
        self.assertTrue(h["fixture_never_live"])
        self.assertTrue(
            h["recipient_breach_never_cleared_by_ack"])
        self.assertTrue(h[
            "count_total_delta_delta_delta_delta_named_"
            "bounded_by_receipts"])
        self.assertTrue(h[
            "count_total_delta_delta_delta_delta_deltas_"
            "null_unknown_never_zero_filled"])
        snap = rec["snapshot"]
        for c in DELTA_COUNTS:
            self.assertIn(c, snap["counts"])
            self.assertLessEqual(snap["counts"][c],
                                 snap["counts"]["receipts"])
        self.assertNotIn(RECIPIENT, json.dumps(r.as_dict()))
        text = render_watch_result(r)
        self.assertIn("sender_called=false", text)
        self.assertIn("ack_means_fixed=false", text)
        self.assertIn("count_total_delta_delta_delta_"
                      "delta_named_bounded_by_receipts=true",
                      text)

    def test_below_deltas_null_on_baseline_never_zero(self):
        _s, _w, _c, audit = _audit()
        r = observe_delivery_audit(_spec(), audit,
                                   observed_at=NOW + 30)
        below = r.receipt["below_threshold"]
        for k in BELOW_DELTAS:
            self.assertIn(k, below)
            self.assertIsNone(below[k], k)
        self.assertIsNone(below["receipt_count_delta_named"])

    def test_no_change_below_deltas_int_named(self):
        _s, _w, _c, audit = _audit()
        spec = _spec()
        first = observe_delivery_audit(spec, audit,
                                       observed_at=NOW + 30)
        second = observe_delivery_audit(
            spec, audit, previous_receipt=first.receipt,
            observed_at=NOW + 31)
        self.assertTrue(second.ok, second.blockers)
        self.assertEqual(_names(second), ["no_change"])
        below = second.receipt["below_threshold"]
        for k in BELOW_DELTAS:
            self.assertIsInstance(below[k], int, k)
            self.assertNotIsInstance(below[k], bool, k)
            self.assertEqual(below[k], 0, k)
        self.assertEqual(second.receipt["sequence"], 2)
        self.assertEqual(
            second.receipt["prev_receipt_sha256"],
            first.receipt["receipt_sha256"])

    def test_derived_from_chain_matches_supplied(self):
        spec_d, watch, chain, audit = _audit()
        spec = _spec()
        supplied = observe_delivery_audit(
            spec, audit, observed_at=NOW + 30)
        derived = observe_delivery_chain_audit(
            spec, spec_d, chain, watch_receipt=watch,
            observed_at=NOW + 30, now=NOW + 22)
        self.assertTrue(derived.ok, derived.blockers)
        self.assertEqual(
            derived.receipt["snapshot"]["audit_sha256"],
            supplied.receipt["snapshot"]["audit_sha256"])
        self.assertEqual(derived.receipt["current_source"],
                         "derived_from_delivery_chain")


class EventWatchTests(unittest.TestCase):
    def test_new_finding_and_resolved(self):
        _s, _w, _c, audit = _audit()
        spec = _spec()
        first = observe_delivery_audit(spec, audit,
                                       observed_at=NOW + 30)
        forged = _forged_audit("recipient_breach_named",
                               "major")
        # breach count/code must agree for snapshot validity
        forged["counts"]["recipient_breach_named"] = 1
        forged = _reseal(forged, "audit_sha256")
        second = observe_delivery_audit(
            spec, forged, previous_receipt=first.receipt,
            observed_at=NOW + 31)
        self.assertTrue(second.ok, second.blockers)
        self.assertIn("new_finding", _names(second))
        self.assertTrue(second.receipt["snapshot"][
            "recipient_breach_named"])
        third = observe_delivery_audit(
            spec, audit, previous_receipt=second.receipt,
            observed_at=NOW + 32)
        self.assertIn("finding_resolved", _names(third))
        self.assertIn("recovered", _names(third))

    def test_fixture_as_live_critical_every_poll(self):
        spec = _spec()
        forged = _forged_audit("fixture_as_live")
        first = observe_delivery_audit(spec, forged,
                                       observed_at=NOW + 30)
        self.assertIn("fixture_as_live", _names(first))
        self.assertEqual(first.outcome, "alert")
        second = observe_delivery_audit(
            spec, forged, previous_receipt=first.receipt,
            observed_at=NOW + 31)
        self.assertIn("fixture_as_live", _names(second))
        ev = [e for e in second.events
              if e["event"] == "fixture_as_live"][0]
        self.assertEqual(ev["severity"], "critical")
        self.assertTrue(ev["alert"])

    def test_ack_as_fixed_carried_never_fixed(self):
        spec = _spec()
        forged = _forged_audit("ack_as_fixed")
        r = observe_delivery_audit(spec, forged,
                                   observed_at=NOW + 30)
        self.assertTrue(r.receipt["snapshot"][
            "ack_claimed_fixed_named"])
        self.assertFalse(r.receipt["honesty"][
            "ack_means_fixed"])
        self.assertIn("ack_means_fixed=false",
                      render_watch_result(r))

    def test_rung_down_tampered_audit_carries_previous(self):
        _s, _w, _c, audit = _audit()
        spec = _spec()
        first = observe_delivery_audit(spec, audit,
                                       observed_at=NOW + 30)
        bad = copy.deepcopy(audit)
        bad["verdict"] = "clean"
        bad["counts"]["acked"] = 99
        second = observe_delivery_audit(
            spec, bad, previous_receipt=first.receipt,
            observed_at=NOW + 31)
        self.assertEqual(_names(second), ["rung_down"])
        self.assertTrue(second.receipt["rung_down"])
        self.assertIsNone(second.receipt["snapshot"])
        self.assertEqual(
            second.receipt["carried_snapshot"],
            first.receipt["snapshot"])
        below = second.receipt["below_threshold"]
        for k in BELOW_DELTAS:
            self.assertIsNone(below[k], k)

    def test_dead_letter_growth_and_ack_rate_drop(self):
        _s, _w, _c, audit = _audit()
        spec = _spec(dead_letter_growth=1, ack_rate_drop=0.1)
        first = observe_delivery_audit(spec, audit,
                                       observed_at=NOW + 30)
        worse = copy.deepcopy(audit)
        worse["counts"]["dead_letter"] += 2
        worse["counts"]["acked"] = 0
        worse = _reseal(worse, "audit_sha256")
        second = observe_delivery_audit(
            spec, worse, previous_receipt=first.receipt,
            observed_at=NOW + 31)
        self.assertTrue(second.ok, second.blockers)
        self.assertIn("dead_letter_growth", _names(second))
        self.assertIn("ack_rate_drop", _names(second))

    def test_fixture_audit_ack_rate_unknown_null(self):
        spec_d, watch, _p = _planned()
        planned = plan_delivery(spec_d, watch, "chat",
                                recipient_ref=RECIPIENT,
                                now=NOW + 20, mode="fixture")
        assert planned.ok, planned.blockers
        done = attempt_delivery(
            spec_d, watch, planned.chain, mode="fixture",
            sender=lambda env: {"status": "acked",
                                "proof": "acked",
                                "ack_ref": "fx-1"},
            authorize=True, now=NOW + 21)
        r = audit_delivery_chain(spec_d, list(done.chain),
                                 watch_receipt=watch,
                                 now=NOW + 22)
        w = observe_delivery_audit(_spec(), r.audit,
                                   observed_at=NOW + 30)
        self.assertTrue(w.ok, w.blockers)
        snap = w.receipt["snapshot"]
        self.assertIsNone(snap["ack_rate"])
        self.assertTrue(snap["ack_rate_unknown_named"])
        self.assertNotIn("fixture_as_live", _names(w))


class DeltaNamingWatchTests(unittest.TestCase):
    def test_inflated_newest_delta_count_rung_down(self):
        _s, _w, _c, audit = _audit()
        forged = copy.deepcopy(audit)
        forged["counts"][
            "count_total_delta_delta_delta_delta_named"] = (
                forged["counts"]["receipts"] + 1)
        forged = _reseal(forged, "audit_sha256")
        r = observe_delivery_audit(_spec(), forged,
                                   observed_at=NOW + 30)
        self.assertEqual(_names(r), ["rung_down"])
        self.assertIsNone(r.receipt["snapshot"])

    def test_inflated_each_delta_level_rung_down(self):
        _s, _w, _c, audit = _audit()
        for c in DELTA_COUNTS:
            forged = copy.deepcopy(audit)
            forged["counts"][c] = (
                forged["counts"]["receipts"] + 5)
            forged = _reseal(forged, "audit_sha256")
            r = observe_delivery_audit(_spec(), forged,
                                       observed_at=NOW + 30)
            self.assertEqual(_names(r), ["rung_down"], c)

    def test_inflated_previous_snapshot_refused(self):
        _s, _w, _c, audit = _audit()
        spec = _spec()
        first = observe_delivery_audit(spec, audit,
                                       observed_at=NOW + 30)
        prev = copy.deepcopy(first.receipt)
        prev["snapshot"]["counts"][
            "count_total_delta_delta_delta_delta_named"] = 999
        prev = _reseal(prev, "receipt_sha256")
        second = observe_delivery_audit(
            spec, audit, previous_receipt=prev,
            observed_at=NOW + 31)
        self.assertFalse(second.ok)
        self.assertIn("prev_receipt_snapshot_invalid",
                      second.blockers)
        for b in second.blockers:
            self.assertTrue(is_known_watch_blocker(b), b)

    def test_delta_movement_named_below_threshold(self):
        _s, _w, _c, audit = _audit()
        spec = _spec()
        first = observe_delivery_audit(spec, audit,
                                       observed_at=NOW + 30)
        moved = copy.deepcopy(audit)
        key = "count_total_delta_delta_delta_delta_named"
        if moved["counts"][key] < moved["counts"]["receipts"]:
            moved["counts"][key] += 1
            moved = _reseal(moved, "audit_sha256")
            second = observe_delivery_audit(
                spec, moved, previous_receipt=first.receipt,
                observed_at=NOW + 31)
            self.assertTrue(second.ok, second.blockers)
            self.assertEqual(second.receipt[
                "below_threshold"][key + "_delta_named"], 1)


class VerifyWatchTests(unittest.TestCase):
    def test_verify_rederives_and_forgery_refused(self):
        _s, _w, _c, audit = _audit()
        spec = _spec()
        r = observe_delivery_audit(spec, audit,
                                   observed_at=NOW + 30)
        v = verify_delivery_audit_watch_receipt(
            spec, r.receipt, audit)
        self.assertTrue(v.ok, v.blockers)
        forged = copy.deepcopy(r.receipt)
        forged["outcome"] = "alert"
        forged = _reseal(forged, "receipt_sha256")
        v2 = verify_delivery_audit_watch_receipt(
            spec, forged, audit)
        self.assertFalse(v2.ok)
        self.assertTrue(any(
            b.startswith("watch_receipt_mismatch:")
            for b in v2.blockers), v2.blockers)

    def test_verify_chain_receipt_and_chain(self):
        spec_d, watch, chain, audit = _audit()
        spec = _spec()
        first = observe_delivery_audit(spec, audit,
                                       observed_at=NOW + 30)
        second = observe_delivery_chain_audit(
            spec, spec_d, chain, watch_receipt=watch,
            previous_receipt=first.receipt,
            observed_at=NOW + 31, now=NOW + 22)
        self.assertTrue(second.ok, second.blockers)
        v = verify_delivery_audit_watch_chain_receipt(
            spec, second.receipt, spec_d, chain,
            watch_receipt=watch,
            previous_receipt=first.receipt, now=NOW + 22)
        self.assertTrue(v.ok, v.blockers)
        vc = verify_delivery_audit_watch_chain(
            spec, [first.receipt, second.receipt])
        self.assertTrue(vc.ok, vc.blockers)
        bad = verify_delivery_audit_watch_chain(
            spec, [second.receipt, first.receipt])
        self.assertFalse(bad.ok)

    def test_previous_tamper_and_clock_refused(self):
        _s, _w, _c, audit = _audit()
        spec = _spec()
        first = observe_delivery_audit(spec, audit,
                                       observed_at=NOW + 30)
        prev = copy.deepcopy(first.receipt)
        prev["sequence"] = 7
        r = observe_delivery_audit(
            spec, audit, previous_receipt=prev,
            observed_at=NOW + 31)
        self.assertFalse(r.ok)
        self.assertIn("prev_receipt_hash_mismatch",
                      r.blockers)
        r2 = observe_delivery_audit(
            spec, audit, previous_receipt=first.receipt,
            observed_at=NOW + 29)
        self.assertFalse(r2.ok)
        self.assertIn("watch_clock_regression", r2.blockers)

    def test_spec_caps_refuse_named_never_clamp(self):
        for kw in ({"ack_rate_floor": 2},
                   {"ack_rate_drop": -1},
                   {"dead_letter_growth": 0},
                   {"dead_letter_growth": 10 ** 9},
                   {"new_finding_severities": ("bogus",)},
                   {"events_enabled": ("bogus",)}):
            r = make_delivery_audit_watch_spec("w1", **kw)
            self.assertFalse(r.ok, kw)
            self.assertTrue(r.blockers, kw)
        self.assertEqual(
            verify_delivery_audit_watch_spec(_spec()), ())
        bad = copy.deepcopy(_spec())
        bad["thresholds"]["dead_letter_growth"] = 5
        self.assertIn("spec_hash_mismatch",
                      verify_delivery_audit_watch_spec(bad))
        self.assertEqual(len(EVENTS), 9)
        self.assertTrue(WATCH_BLOCKERS)

    def test_secret_refused_no_echo(self):
        _s, _w, _c, audit = _audit()
        bad = copy.deepcopy(audit)
        bad["finding_codes"] = [SECRET]
        r = observe_delivery_audit(_spec(), bad,
                                   observed_at=NOW + 30)
        self.assertFalse(r.ok)
        self.assertNotIn(SECRET, json.dumps(r.as_dict()))
        self.assertNotIn(SECRET, render_watch_result(r))

    def test_import_export_strict(self):
        _s, _w, _c, audit = _audit()
        spec = _spec()
        r = observe_delivery_audit(spec, audit,
                                   observed_at=NOW + 30)
        text = export_watch_receipt_json(r.receipt)
        self.assertIsNotNone(text)
        back = import_watch_receipt(text)
        self.assertTrue(back.ok, back.blockers)
        self.assertEqual(back.receipt, r.receipt)
        dup = import_watch_receipt('{"a": 1, "a": 2}')
        self.assertFalse(dup.ok)
        self.assertIn("import_duplicate_json_keys",
                      dup.blockers)
        sback = import_watch_spec(json.dumps(spec))
        self.assertTrue(sback.ok, sback.blockers)

    def test_cli_watch_verify_only_no_send(self):
        _s, _w, _c, audit = _audit()
        spec = _spec()
        with tempfile.TemporaryDirectory() as td:
            td = pathlib.Path(td)
            (td / "spec.json").write_text(json.dumps(spec))
            (td / "audit.json").write_text(json.dumps(audit))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = main(["--spec-json", str(td / "spec.json"),
                           "--audit-receipt-json",
                           str(td / "audit.json"),
                           "--observed-at", str(NOW + 30),
                           "--json"])
            self.assertEqual(rc, 0, out.getvalue())
            receipt = json.loads(out.getvalue())["receipt"]
            (td / "watch.json").write_text(json.dumps(receipt))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = main(["--spec-json", str(td / "spec.json"),
                           "--audit-receipt-json",
                           str(td / "audit.json"),
                           "--verify-receipt-json",
                           str(td / "watch.json")])
            self.assertEqual(rc, 0, out.getvalue())
            self.assertIn("verify_ok=true", out.getvalue())
            for flag in ("--send", "--plan", "--apply"):
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    with self.assertRaises(SystemExit):
                        main(["--spec-json",
                              str(td / "spec.json"), flag])

    def test_docs_over_10kb_census_unchanged(self):
        root = pathlib.Path(__file__).resolve().parents[1]
        for rel in ("README.md", "docs/SUITE_RUNTIME.md",
                    "ARCHITECTURE.md",
                    "docs/SCP_AW_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_AUDIT_WATCH_DELIVERY_AUDIT_WATCH.md"):
            data = (root / rel).read_bytes()
            self.assertGreater(len(data), 10240, rel)
        census = (root / "tests/registry_census.py").read_text()
        self.assertIn("SCHEMA_DELEGATED_BASELINE_TOOLS = 16",
                      census)
        self.assertIn("SCHEMA_DELEGATED_BASELINE_PARAMS = 171",
                      census)
        self.assertIn('"undeclared_delegated": None', census)
        doc = (root / "docs/SCP_AW_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_AUDIT_WATCH_DELIVERY_AUDIT_WATCH.md").read_text()
        self.assertIn("1187", doc)
        self.assertIn("16/171", doc)
        self.assertIn("PR #685", doc)


if __name__ == "__main__":
    unittest.main()
