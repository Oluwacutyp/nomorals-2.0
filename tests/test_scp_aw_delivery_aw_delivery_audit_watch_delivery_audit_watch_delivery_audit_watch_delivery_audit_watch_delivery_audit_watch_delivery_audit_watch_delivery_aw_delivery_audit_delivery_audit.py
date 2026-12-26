"""Delivery audit + audit-watch + verify over PR #770.

Proves read-only audit/watch/verify over PR #770 delivery
receipts: sent vs plan-only recount, present-or-null
totals never zero-filled, delivery keys re-derived
(mismatch critical), duplicate keys counted, forged
external/fixed/gating/fixture-live claims critical,
sealed zero thresholds, external_send_claimed=false
fixed_claimed=false gating_authorized=false always,
fixture != live, ack/watch != fixed, count-total-delta
x6 naming int-or-null bounded by receipts, secret
refusal un-echoed, CLI audit/verify/observe only,
census 1187 ceiling None baseline 16/171. PR #728
predecessor failures carried named in PR body/doc,
not claimed fixed here.
"""
from __future__ import annotations
import contextlib, copy, hashlib, io, json, pathlib
import tempfile, unittest
from nomorals.tools.scp_aw_delivery_aw_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_aw_delivery_audit_delivery import (
    attempt_delivery, plan_delivery)
from nomorals.tools.scp_aw_delivery_aw_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_aw_delivery_audit_delivery_audit import (
    audit_delivery_chain, export_delivery_audit_json,
    export_audit_watch_json, import_audit_watch_receipt,
    import_delivery_audit, is_known_audit_blocker,
    is_known_watch_blocker, main, make_audit_watch_spec,
    observe_delivery_audit, render_audit_watch,
    render_delivery_audit, verify_audit_watch,
    verify_audit_watch_spec, verify_delivery_audit)
from nomorals.tools.scp_aw_delivery_aw_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit import (
    make_audit_watch_spec as _make747,
    observe_delivery_audit as _observe747)
from tests.test_scp_aw_delivery_aw_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_aw_delivery_audit_delivery import (
    NOW, RECIPIENT, _ack_sender, _audit_receipt, _planned,
    _reseal, _watch, _wspec)

X5 = "count_total_delta_delta_delta_delta_delta_named"
X6 = X5.replace("_named", "_delta_named")
X6_DELTA = X6 + "_delta_named"


def _acked():
    spec, watch, planned = _planned()
    done = attempt_delivery(
        spec, watch, list(planned.chain),
        sender=_ack_sender([]), authorize=True, now=NOW + 61)
    assert done.ok, done.blockers
    return spec, watch, list(done.chain)


def _audit(spec, chain, watch=None, now=NOW + 62):
    r = audit_delivery_chain(spec, chain,
                             watch_receipt=watch, now=now)
    assert r.ok, r.blockers
    return r


def _codes(r):
    return {f["code"] for f in r.findings}


def _wspec2(**kw):
    r = make_audit_watch_spec("scp770-delivery-audit", **kw)
    assert r.ok, r.blockers
    return r.spec


class RecountTests(unittest.TestCase):
    def test_plan_only_recount_totals_present(self):
        spec, watch, planned = _planned()
        r = _audit(spec, list(planned.chain), watch)
        c = r.audit["counts"]
        self.assertEqual(c["sent_receipts"], 0)
        self.assertEqual(c["plan_only_receipts"], 1)
        self.assertEqual(r.audit["totals"]["sent_total"], 0)
        self.assertEqual(
            r.audit["totals"]["plan_only_total"], 1)
        self.assertIn("planned_without_attempt", _codes(r))

    def test_acked_sent_recount_ack_not_fixed(self):
        spec, watch, chain = _acked()
        r = _audit(spec, chain, watch)
        c = r.audit["counts"]
        self.assertEqual(c["sent_receipts"], 1)
        self.assertEqual(c["plan_only_receipts"], 1)
        self.assertEqual(c["duplicate_delivery_keys"], 0)
        self.assertFalse(r.audit["honesty"]["fixed_claimed"])
        self.assertFalse(
            r.audit["honesty"]["external_send_claimed"])
        self.assertFalse(
            r.audit["honesty"]["gating_authorized"])
        self.assertFalse(r.as_dict()["fixed_claimed"])
        self.assertFalse(r.as_dict()["gating_authorized"])

    def test_empty_chain_totals_null_never_zero(self):
        spec, watch, _p = _planned()
        r = _audit(spec, [], watch)
        for v in r.audit["totals"].values():
            self.assertIsNone(v)
        self.assertIn("chain_empty_named", _codes(r))

    def test_rung_down_payload_totals_null(self):
        down = _observe747(_wspec(), {},
                           observed_at=NOW + 50)
        spec, _w, planned = _planned(watch=down.receipt)
        r = _audit(spec, list(planned.chain), down.receipt)
        self.assertIsNone(r.audit["totals"][
            "payload_counts_present_total"])
        self.assertIsNone(r.audit["totals"][
            "recipient_breach_count_total"])
        self.assertEqual(r.audit["totals"]["sent_total"], 0)

    def test_suppressed_duplicate_key_counted(self):
        spec, watch, chain = _acked()
        again = plan_delivery(
            spec, watch, "chat", recipient_ref=RECIPIENT,
            now=NOW + 62, previous_receipts=chain)
        r = _audit(spec, list(again.chain), watch)
        c = r.audit["counts"]
        self.assertEqual(c["duplicate_delivery_keys"], 1)
        self.assertIn("duplicate_delivery_key_named",
                      _codes(r))
        self.assertEqual(c["sent_receipts"], 1)
        self.assertEqual(c["plan_only_receipts"], 2)

    def test_partial_never_acked_sent_named(self):
        spec, watch, planned = _planned()
        done = attempt_delivery(
            spec, watch, list(planned.chain),
            sender=lambda env: {
                "status": "partial", "proof": "received",
                "ack_ref": "part-770", "retryable": True},
            authorize=True, now=NOW + 61)
        r = _audit(spec, list(done.chain), watch)
        self.assertEqual(r.audit["counts"]["partial"], 1)
        self.assertEqual(r.audit["counts"]["acked"], 0)
        self.assertEqual(r.audit["counts"]["sent_receipts"], 1)

    def test_fixture_sent_never_live(self):
        spec, watch, planned = _planned(mode="fixture")
        done = attempt_delivery(
            spec, watch, list(planned.chain),
            sender=lambda env: {
                "status": "acked", "proof": "acked",
                "ack_ref": "fx-770"},
            authorize=True, now=NOW + 61)
        r = _audit(spec, list(done.chain), watch)
        self.assertEqual(
            r.audit["counts"]["fixture_receipts"], 3)
        self.assertNotIn("fixture_as_live", _codes(r))
        self.assertIn("fixture_never_live=true",
                      render_delivery_audit(r))


class ForgeryTests(unittest.TestCase):
    def _forged(self, mutate):
        spec, watch, chain = _acked()
        chain = copy.deepcopy(chain)
        mutate(chain[-1])
        chain[-1] = _reseal(chain[-1], "receipt_sha256")
        return _audit(spec, chain, watch)

    def test_external_send_claim_forged_critical(self):
        r = self._forged(lambda b: b["honesty"].update(
            external_send_claimed=True))
        self.assertIn("external_send_claim_forged", _codes(r))
        self.assertEqual(r.verdict, "invalid")
        self.assertEqual(r.audit["counts"][
            "external_send_claim_forged_named"], 1)

    def test_fixed_claim_forged_critical(self):
        r = self._forged(lambda b: b["honesty"].update(
            fixed_claimed=True))
        self.assertIn("fixed_claim_forged", _codes(r))
        self.assertEqual(r.verdict, "invalid")

    def test_gating_claim_forged_critical(self):
        r = self._forged(lambda b: b["honesty"].update(
            gating_authorized=True))
        self.assertIn("gating_claim_forged", _codes(r))
        self.assertEqual(r.verdict, "invalid")
        self.assertFalse(
            r.audit["honesty"]["gating_authorized"])

    def test_fixture_live_claim_forged_critical(self):
        spec, watch, planned = _planned(mode="fixture")
        chain = copy.deepcopy(list(planned.chain))
        chain[-1]["live"] = True
        chain[-1] = _reseal(chain[-1], "receipt_sha256")
        r = _audit(spec, chain, watch)
        self.assertIn("fixture_as_live", _codes(r))
        self.assertIn("fixture_live_claim_forged", _codes(r))
        self.assertEqual(r.verdict, "invalid")

    def test_delivery_key_mismatch_critical(self):
        r = self._forged(lambda b: b.update(
            dedupe_key="0" * 64))
        self.assertIn("delivery_key_mismatch", _codes(r))
        self.assertIn("dedupe_key_mismatch", _codes(r))
        self.assertEqual(r.verdict, "invalid")

    def test_plan_only_sender_claim_forged(self):
        spec, watch, planned = _planned()
        chain = copy.deepcopy(list(planned.chain))
        chain[-1]["proof_level"] = "handed_off"
        chain[-1] = _reseal(chain[-1], "receipt_sha256")
        r = _audit(spec, chain, watch)
        self.assertIn("plan_only_sender_claim_forged",
                      _codes(r))
        self.assertEqual(r.verdict, "invalid")

    def test_zero_filled_x5_delta_flagged_x6(self):
        down = _observe747(_wspec(), {},
                           observed_at=NOW + 50)
        spec, _w, planned = _planned(watch=down.receipt)
        chain = copy.deepcopy(list(planned.chain))
        chain[-1]["payload"][X5 + "_delta_named"] = 0
        chain[-1]["payload_sha256"] = hashlib.sha256(
            json.dumps(chain[-1]["payload"], sort_keys=True,
                       separators=(",", ":")).encode()
        ).hexdigest()
        chain[-1] = _reseal(chain[-1], "receipt_sha256")
        r = _audit(spec, chain, down.receipt)
        self.assertIn(
            "count_total_delta_delta_delta_delta_delta_"
            "delta_inconsistent", _codes(r))

    def test_inflated_x5_count_flagged(self):
        spec, watch, chain = _acked()
        chain = copy.deepcopy(chain)
        p = chain[-1]["payload"]
        p["counts"][X5] = p["counts"]["receipts"] + 1
        chain[-1]["payload_sha256"] = hashlib.sha256(
            json.dumps(p, sort_keys=True,
                       separators=(",", ":")).encode()
        ).hexdigest()
        chain[-1] = _reseal(chain[-1], "receipt_sha256")
        r = _audit(spec, chain, watch)
        self.assertIn("count_totals_inconsistent", _codes(r))

    def test_second_poll_x6_tallied_bounded(self):
        first = _watch()
        second = _watch(previous=first, at=NOW + 51)
        spec, _w, planned = _planned(watch=second)
        r = _audit(spec, list(planned.chain), second)
        self.assertGreaterEqual(r.audit["counts"][X6], 1)
        self.assertLessEqual(r.audit["counts"][X6],
                             r.audit["counts"]["receipts"])

    def test_secret_refused_no_echo(self):
        spec, watch, chain = _acked()
        chain = copy.deepcopy(chain)
        chain[-1]["disposition"] = "token=supersecret770"
        r = audit_delivery_chain(spec, chain,
                                 watch_receipt=watch)
        self.assertFalse(r.ok)
        self.assertIn("secret_like_input_refused",
                      r.blockers)
        self.assertNotIn("supersecret770",
                         render_delivery_audit(r))

    def test_breach_ack_never_clears(self):
        audit = copy.deepcopy(_audit_receipt())
        audit["finding_codes"] = sorted(
            set(audit["finding_codes"])
            | {"recipient_breach_named"})
        audit["counts"]["recipient_breach_named"] = 1
        audit = _reseal(audit, "audit_sha256")
        watch = _watch(audit=audit)
        spec, _w, planned = _planned(watch=watch)
        done = attempt_delivery(
            spec, watch, list(planned.chain),
            sender=_ack_sender([]), authorize=True,
            now=NOW + 61)
        r = _audit(spec, list(done.chain), watch)
        self.assertGreaterEqual(
            r.audit["counts"]["recipient_breach_named"], 1)
        self.assertIn("recipient_breach_named", _codes(r))


class WatchTests(unittest.TestCase):
    def _watch2(self, audit, previous=None, at=NOW + 80,
                spec=None):
        r = observe_delivery_audit(
            spec or _wspec2(), audit,
            previous_receipt=previous, observed_at=at)
        assert r.ok, r.blockers
        return r

    def test_baseline_deltas_null_never_zero(self):
        spec, watch, chain = _acked()
        audit = _audit(spec, chain, watch).audit
        r = self._watch2(audit)
        below = r.receipt["below_threshold"]
        for f in ("sent_delta_named", "plan_only_delta_named",
                  "duplicate_delivery_keys_delta_named",
                  X6_DELTA):
            self.assertIsNone(below[f], f)
        self.assertFalse(r.as_dict()["external_send_claimed"])
        self.assertIn("gating_authorized=false",
                      render_audit_watch(r))

    def test_second_poll_deltas_int(self):
        spec, watch, chain = _acked()
        audit = _audit(spec, chain, watch).audit
        first = self._watch2(audit).receipt
        second = self._watch2(audit, previous=first,
                              at=NOW + 81).receipt
        below = second["below_threshold"]
        self.assertEqual(below["sent_delta_named"], 0)
        self.assertEqual(below[X6_DELTA], 0)
        self.assertIsInstance(below["plan_only_delta_named"],
                              int)

    def test_rung_down_null_deltas_carried(self):
        spec, watch, chain = _acked()
        audit = _audit(spec, chain, watch).audit
        first = self._watch2(audit).receipt
        down = self._watch2({}, previous=first,
                            at=NOW + 81).receipt
        self.assertTrue(down["rung_down"])
        self.assertIsNotNone(down["carried_snapshot"])
        self.assertIsNone(
            down["below_threshold"]["sent_delta_named"])
        self.assertEqual(down["outcome"], "alert")

    def test_zero_thresholds_sealed_valid(self):
        spec = _wspec2(ack_rate_floor=0,
                       dead_letter_threshold=0)
        self.assertEqual(verify_audit_watch_spec(spec), ())
        bad = copy.deepcopy(spec)
        bad["dead_letter_threshold"] = 1
        self.assertIn("watch_spec_hash_mismatch",
                      verify_audit_watch_spec(bad))
        bad2 = _wspec2(ack_rate_floor=0)
        bad2["ack_rate_floor"] = 0.5
        self.assertIn("watch_spec_hash_mismatch",
                      verify_audit_watch_spec(bad2))

    def test_zero_dead_letter_threshold_growth(self):
        spec, watch, chain = _acked()
        audit = _audit(spec, chain, watch).audit
        wspec = _wspec2(ack_rate_floor=0,
                        dead_letter_threshold=0)
        first = self._watch2(audit, spec=wspec).receipt
        grown = copy.deepcopy(audit)
        grown["counts"]["dead_letter"] = 1
        grown = _reseal(grown, "audit_sha256")
        second = self._watch2(grown, previous=first,
                              at=NOW + 81, spec=wspec).receipt
        names = {e["event"] for e in second["events"]}
        self.assertIn("dead_letter_growth", names)

    def test_watch_spec_caps_refuse_named(self):
        r = make_audit_watch_spec(
            "scp770-delivery-audit", ack_rate_floor=2)
        self.assertFalse(r.ok)
        self.assertIn("ack_rate_floor_invalid", r.blockers)
        r = make_audit_watch_spec(
            "scp770-delivery-audit",
            dead_letter_threshold=501)
        self.assertIn("dead_letter_threshold_invalid",
                      r.blockers)
        self.assertTrue(is_known_watch_blocker(
            "dead_letter_threshold_invalid"))


class VerifyImportCliTests(unittest.TestCase):
    def test_verify_audit_exact_and_forgery_refuses(self):
        spec, watch, chain = _acked()
        audit = _audit(spec, chain, watch).audit
        v = verify_delivery_audit(audit, spec, chain, watch)
        self.assertTrue(v.ok, v.blockers)
        bad = copy.deepcopy(audit)
        bad["counts"]["sent_receipts"] = 99
        bad = _reseal(bad, "audit_sha256")
        v = verify_delivery_audit(bad, spec, chain, watch)
        self.assertFalse(v.ok)
        self.assertIn("audit_rederive_mismatch", v.blockers)
        self.assertFalse(v.as_dict()["fixed_claimed"])

    def test_verify_watch_forgery_refuses(self):
        spec, watch, chain = _acked()
        audit = _audit(spec, chain, watch).audit
        wspec = _wspec2()
        receipt = observe_delivery_audit(
            wspec, audit, observed_at=NOW + 80).receipt
        v = verify_audit_watch(receipt, wspec, audit)
        self.assertTrue(v.ok, v.blockers)
        bad = copy.deepcopy(receipt)
        bad["below_threshold"]["sent_delta_named"] = 0
        bad = _reseal(bad, "receipt_sha256")
        v = verify_audit_watch(bad, wspec, audit)
        self.assertFalse(v.ok)
        self.assertIn("watch_rederive_mismatch", v.blockers)

    def test_import_export_strict(self):
        spec, watch, chain = _acked()
        audit = _audit(spec, chain, watch).audit
        text = export_delivery_audit_json(audit)
        self.assertIsNotNone(text)
        self.assertTrue(import_delivery_audit(text).ok)
        dup = '{"a": 1, "a": 2}'
        self.assertIn("import_duplicate_json_keys",
                      import_delivery_audit(dup).blockers)
        wspec = _wspec2()
        receipt = observe_delivery_audit(
            wspec, audit, observed_at=NOW + 80).receipt
        wtext = export_audit_watch_json(receipt)
        self.assertTrue(import_audit_watch_receipt(wtext).ok)
        self.assertTrue(is_known_audit_blocker(
            "audit_rederive_mismatch"))

    def test_cli_audit_verify_observe_no_send(self):
        spec, watch, chain = _acked()
        audit = _audit(spec, chain, watch).audit
        with tempfile.TemporaryDirectory() as td:
            td = pathlib.Path(td)
            (td / "spec.json").write_text(json.dumps(spec))
            (td / "chain.json").write_text(json.dumps(chain))
            (td / "watch.json").write_text(json.dumps(watch))
            (td / "audit.json").write_text(json.dumps(audit))
            (td / "wspec.json").write_text(
                json.dumps(_wspec2()))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = main(["--spec-json", str(td / "spec.json"),
                           "--chain-json",
                           str(td / "chain.json"),
                           "--watch-receipt-json",
                           str(td / "watch.json"),
                           "--now", str(NOW + 62)])
            self.assertEqual(rc, 0, out.getvalue())
            self.assertIn("external_send_claimed=false",
                          out.getvalue())
            self.assertIn("gating_authorized=false",
                          out.getvalue())
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = main(["--watch-spec-json",
                           str(td / "wspec.json"),
                           "--observe-audit-json",
                           str(td / "audit.json"),
                           "--now", str(NOW + 80)])
            self.assertEqual(rc, 0, out.getvalue())
            self.assertIn("watch_means_fixed=false",
                          out.getvalue())
            for flag in ("--send", "--apply", "--write",
                         "--plan"):
                with self.assertRaises(SystemExit):
                    with contextlib.redirect_stderr(
                            io.StringIO()):
                        main([flag])

    def test_docs_over_10kb_census_unchanged(self):
        root = pathlib.Path(__file__).resolve().parents[1]
        doc_rel = ("docs/SCP_AW_DELIVERY_AW_DELIVERY_"
                   "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_"
                   "DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_"
                   "WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_"
                   "AUDIT_WATCH_DELIVERY_AW_DELIVERY_"
                   "AUDIT_DELIVERY_AUDIT.md")
        for rel in ("README.md", "docs/SUITE_RUNTIME.md",
                    "ARCHITECTURE.md", doc_rel):
            data = (root / rel).read_bytes()
            self.assertGreater(len(data), 10240, rel)
        census = (root / "tests/registry_census.py").read_text()
        self.assertIn("TOOL_CENSUS = 1187", census)
        self.assertIn("SCHEMA_DELEGATED_BASELINE_TOOLS = 16",
                      census)
        self.assertIn("SCHEMA_DELEGATED_BASELINE_PARAMS = 171",
                      census)
        self.assertIn('"undeclared_delegated": None', census)
        doc = (root / doc_rel).read_text()
        for needle in ("1187", "16/171", "PR #770",
                       "gating_authorized=false",
                       "test_verify_rehashed_forgery_refuses",
                       "test_cli_plan_verify_only_no_send"):
            self.assertIn(needle, doc)


if __name__ == "__main__":
    unittest.main()
