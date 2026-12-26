"""Delivery audit + audit-watch + verify over PR #728.

Proves read-only audit of PR #728 delivery receipts plus
audit-watch observation and exact verify: closed findings,
count-total naming bounded by receipts, int-or-null
deltas never zero-filled including the newest level,
fixture never live, ack/watch/audit never fixed, secret
refusal un-echoed, CLI audit/observe/verify only,
receipt-only no sender called, census 1187 ceiling None
baseline 16/171.
"""
from __future__ import annotations
import contextlib, copy, hashlib, io, json, pathlib
import tempfile, unittest
from nomorals.tools.scp_aw_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery import (
    attempt_delivery)
from nomorals.tools.scp_aw_delivery_aw_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit import (
    AUDIT_FINDINGS, COUNT_FIELDS, audit_delivery_chain,
    export_audit_watch_json, export_delivery_audit_json,
    import_audit_watch_receipt, import_delivery_audit,
    is_known_audit_blocker, is_known_watch_blocker, main,
    make_audit_watch_spec, observe_delivery_audit,
    render_audit_watch, render_delivery_audit,
    verify_audit_watch, verify_audit_watch_spec,
    verify_delivery_audit)
from tests.test_scp_aw_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery import (
    RECIPIENT_SHA, _ack_sender, _dspec, _planned, _watch)
from tests.test_ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch import NOW

NEW_COUNT = ("count_total_delta_delta_delta_delta_"
             "delta_named")
NEW_DELTA = NEW_COUNT + "_delta_named"
PAYLOAD_DELTA = ("count_total_delta_delta_delta_delta_"
                 "named_delta_named")
SECRET = "api_key=supersecretvalue123456"


def _reseal(body, field):
    body = {k: v for k, v in body.items() if k != field}
    body[field] = hashlib.sha256(json.dumps(
        body, sort_keys=True,
        separators=(",", ":")).encode()).hexdigest()
    return body


def _reseal_receipt(receipt):
    receipt["payload_sha256"] = hashlib.sha256(json.dumps(
        receipt["payload"], sort_keys=True,
        separators=(",", ":")).encode()).hexdigest()
    return _reseal(receipt, "receipt_sha256")


class Fixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spec, cls.watch, planned = _planned()
        done = attempt_delivery(
            cls.spec, cls.watch, list(planned.chain),
            sender=_ack_sender([]), authorize=True,
            now=NOW + 41)
        assert done.ok, done.blockers
        cls.chain = [copy.deepcopy(r) for r in done.chain]
        cls.planned_chain = [copy.deepcopy(r)
                             for r in planned.chain]
        r = audit_delivery_chain(
            cls.spec, copy.deepcopy(cls.chain),
            watch_receipt=cls.watch, now=NOW + 42)
        assert r.ok, r.blockers
        cls.audit_result = r
        cls.audit_receipt = r.audit
        w = make_audit_watch_spec("scp728-audit-watch")
        assert w.ok, w.blockers
        cls.wspec = w.spec

    def run_audit(self, chain=None, spec=None, watch="keep",
              now=NOW + 42):
        return audit_delivery_chain(
            spec or self.spec,
            copy.deepcopy(chain if chain is not None
                          else self.chain),
            watch_receipt=(self.watch if watch == "keep"
                           else watch), now=now)

    def codes(self, result):
        return {f["code"] for f in result.findings}


class AuditTests(Fixture):
    def test_clean_acked_audit_counts_bounded(self):
        r = self.audit_result
        self.assertTrue(r.ok, r.blockers)
        self.assertEqual(r.verdict, "clean", r.findings)
        self.assertTrue(r.valid)
        counts = r.audit["counts"]
        self.assertEqual(set(counts), set(COUNT_FIELDS))
        self.assertIn(NEW_COUNT, counts)
        self.assertLessEqual(counts[NEW_COUNT],
                             counts["receipts"])
        self.assertEqual(counts["acked"], 1)
        self.assertFalse(r.as_dict()["sender_called"])
        self.assertIn("sender_called=false",
                      render_delivery_audit(r))
        self.assertIn(NEW_COUNT + "=",
                      render_delivery_audit(r))

    def test_verify_audit_exact_and_forgery_refuses(self):
        v = verify_delivery_audit(
            self.audit_receipt, self.spec, self.chain,
            watch_receipt=self.watch)
        self.assertTrue(v.ok, v.blockers)
        bad = copy.deepcopy(self.audit_receipt)
        bad["verdict"] = "attention"
        bad = _reseal(bad, "audit_sha256")
        v = verify_delivery_audit(
            bad, self.spec, self.chain,
            watch_receipt=self.watch)
        self.assertFalse(v.ok)
        self.assertIn("audit_rederive_mismatch", v.blockers)

    def test_tampered_receipt_hash_finding(self):
        chain = copy.deepcopy(self.chain)
        chain[-1]["state"] = "acked"
        chain[-1]["attempt"] = 99
        r = self.run_audit(chain)
        self.assertIn("receipt_hash_mismatch",
                      self.codes(r))
        self.assertEqual(r.verdict, "invalid")

    def test_inflated_payload_count_level_flags(self):
        chain = copy.deepcopy(self.chain)
        counts = chain[-1]["payload"]["counts"]
        counts["count_total_delta_delta_delta_delta_"
               "named"] = counts["receipts"] + 1
        chain[-1] = _reseal_receipt(chain[-1])
        r = self.run_audit(chain)
        self.assertIn("count_totals_inconsistent",
                      self.codes(r))

    def test_nonint_new_delta_flags_new_finding(self):
        chain = copy.deepcopy(self.chain)
        chain[-1]["payload"][PAYLOAD_DELTA] = True
        chain[-1] = _reseal_receipt(chain[-1])
        r = self.run_audit(chain)
        self.assertIn(
            "count_total_delta_delta_delta_delta_delta_"
            "inconsistent", self.codes(r))
        self.assertIn(
            "count_total_delta_delta_delta_delta_delta_"
            "inconsistent", AUDIT_FINDINGS)

    def test_zero_filled_baseline_delta_not_clean(self):
        chain = copy.deepcopy(self.chain)
        self.assertIsNone(chain[-1]["payload"]
                          [PAYLOAD_DELTA])
        chain[-1]["payload"][PAYLOAD_DELTA] = 0
        chain[-1] = _reseal_receipt(chain[-1])
        r = self.run_audit(chain)
        self.assertNotEqual(r.verdict, "clean")

    def test_fixture_as_live_and_ack_as_fixed_critical(self):
        chain = copy.deepcopy(self.chain)
        chain[-1]["ack_means_fixed"] = True
        chain[-1] = _reseal(chain[-1], "receipt_sha256")
        r = self.run_audit(chain)
        self.assertIn("ack_as_fixed", self.codes(r))
        chain = copy.deepcopy(self.chain)
        chain[-1]["mode"] = "fixture"
        chain[-1] = _reseal(chain[-1], "receipt_sha256")
        r = self.run_audit(chain)
        self.assertIn("fixture_as_live", self.codes(r))

    def test_secret_refused_never_echoed(self):
        chain = copy.deepcopy(self.chain)
        chain[-1]["disposition"] = SECRET
        r = self.run_audit(chain)
        self.assertFalse(r.ok)
        self.assertEqual(r.blockers,
                         ("secret_like_input_refused",))
        self.assertNotIn(SECRET, json.dumps(r.as_dict()))

    def test_empty_and_planned_named(self):
        r = self.run_audit([])
        self.assertIn("chain_empty_named", self.codes(r))
        r = self.run_audit(self.planned_chain)
        self.assertIn("planned_without_attempt",
                      self.codes(r))
        self.assertFalse(r.valid)

    def test_partial_pending_never_acked(self):
        spec, watch, planned = _planned()
        r = attempt_delivery(
            spec, watch, list(planned.chain),
            sender=lambda env: {
                "status": "partial", "proof": "received",
                "ack_ref": "ack-p", "retryable": True},
            authorize=True, now=NOW + 41)
        self.assertIn(r.outcome, ("partial", "dead_letter"))
        a = audit_delivery_chain(
            spec, list(r.chain), watch_receipt=watch,
            now=NOW + 42)
        self.assertIn("partial_retry_pending_named",
                      self.codes(a))
        self.assertEqual(a.audit["counts"]["acked"], 0)
        self.assertEqual(
            a.audit["counts"]["partial_retry_pending"], 1)

    def test_dead_letter_unresolved_named(self):
        spec, watch, planned = _planned()
        r = attempt_delivery(
            spec, watch, list(planned.chain),
            sender=lambda env: {
                "status": "failed",
                "error_kind": "recipient_unreachable",
                "retryable": False},
            authorize=True, now=NOW + 41)
        self.assertIn(r.outcome, ("partial", "dead_letter"))
        a = audit_delivery_chain(
            spec, list(r.chain), watch_receipt=watch,
            now=NOW + 42)
        self.assertIn("dead_letter_unresolved",
                      self.codes(a))
        self.assertEqual(a.audit["counts"]["dead_letter"],
                         1)

    def test_recipient_not_allowlisted_named(self):
        other = hashlib.sha256(b"other-room").hexdigest()
        spec = _dspec(self.watch,
                      recipient_allowlist_sha256=(other,))
        r = self.run_audit(spec=spec)
        self.assertIn("recipient_not_allowlisted",
                      self.codes(r))

    def test_chain_cap_refuses_not_truncates(self):
        r = audit_delivery_chain(
            self.spec, [{}] * 501, now=NOW + 42)
        self.assertFalse(r.ok)
        self.assertIn("chain_too_large_refused_not_"
                      "truncated", r.blockers)
        self.assertTrue(is_known_audit_blocker(
            r.blockers[0]))

    def test_import_export_audit_strict(self):
        text = export_delivery_audit_json(self.audit_receipt)
        self.assertIsNotNone(text)
        back = import_delivery_audit(text)
        self.assertTrue(back.ok, back.blockers)
        self.assertEqual(back.audit, self.audit_receipt)
        dup = import_delivery_audit('{"a": 1, "a": 2}')
        self.assertFalse(dup.ok)


class WatchTests(Fixture):
    def observe(self, audit=None, previous=None,
                at=NOW + 50, spec=None):
        return observe_delivery_audit(
            spec or self.wspec,
            self.audit_receipt if audit is None else audit,
            previous_receipt=previous, observed_at=at)

    def test_watch_spec_caps_refuse_named(self):
        for kw, blocker in (
                ({"ack_rate_floor": 2},
                 "ack_rate_floor_invalid"),
                ({"ack_rate_floor": True},
                 "ack_rate_floor_invalid"),
                ({"dead_letter_threshold": 501},
                 "dead_letter_threshold_invalid"),
                ({"dead_letter_threshold": -1},
                 "dead_letter_threshold_invalid")):
            r = make_audit_watch_spec("scp728-audit-watch",
                                      **kw)
            self.assertFalse(r.ok)
            self.assertIn(blocker, r.blockers)
        bad = copy.deepcopy(self.wspec)
        bad["dead_letter_threshold"] = 9
        self.assertIn("watch_spec_hash_mismatch",
                      verify_audit_watch_spec(bad))
        self.assertTrue(is_known_watch_blocker(
            "watch_spec_hash_mismatch"))

    def test_baseline_deltas_null_never_zero_filled(self):
        r = self.observe()
        self.assertTrue(r.ok, r.blockers)
        below = r.receipt["below_threshold"]
        self.assertIn(NEW_DELTA, below)
        for field, value in below.items():
            self.assertIsNone(value, field)
        self.assertEqual(
            [e["event"] for e in r.receipt["events"]],
            ["baseline"])
        self.assertFalse(r.as_dict()["sender_called"])
        self.assertIn("watch_means_fixed=false",
                      render_audit_watch(r))

    def test_second_poll_int_deltas_named(self):
        first = self.observe().receipt
        second = self.observe(previous=first,
                              at=NOW + 51).receipt
        below = second["below_threshold"]
        self.assertEqual(below[NEW_DELTA], 0)
        self.assertIsInstance(below["receipt_count_"
                                    "delta_named"], int)
        self.assertNotIsInstance(below[NEW_DELTA], bool)
        self.assertEqual(second["sequence"], 2)
        self.assertEqual(second["prev_receipt_sha256"],
                         first["receipt_sha256"])

    def test_rung_down_null_carried_then_recovered(self):
        first = self.observe().receipt
        down = self.observe(audit={}, previous=first,
                            at=NOW + 51)
        self.assertTrue(down.ok, down.blockers)
        self.assertTrue(down.receipt["rung_down"])
        self.assertIsNone(down.receipt["snapshot"])
        self.assertIsNotNone(
            down.receipt["carried_snapshot"])
        for value in down.receipt["below_threshold"] \
                .values():
            self.assertIsNone(value)
        self.assertEqual(down.outcome, "alert")
        back = self.observe(previous=down.receipt,
                            at=NOW + 52)
        self.assertIn("audit_recovered",
                      [e["event"]
                       for e in back.receipt["events"]])

    def test_inflated_audit_count_rung_downs(self):
        bad = copy.deepcopy(self.audit_receipt)
        bad["counts"][NEW_COUNT] = \
            bad["counts"]["receipts"] + 1
        bad = _reseal(bad, "audit_sha256")
        r = self.observe(audit=bad)
        self.assertTrue(r.receipt["rung_down"])

    def test_verify_watch_forgery_refuses(self):
        first = self.observe().receipt
        v = verify_audit_watch(first, self.wspec,
                               self.audit_receipt)
        self.assertTrue(v.ok, v.blockers)
        bad = copy.deepcopy(first)
        bad["outcome"] = "alert"
        bad = _reseal(bad, "receipt_sha256")
        v = verify_audit_watch(bad, self.wspec, self.audit_receipt)
        self.assertFalse(v.ok)
        self.assertIn("watch_rederive_mismatch",
                      v.blockers)

    def test_previous_mismatch_and_secret_refuse(self):
        first = self.observe().receipt
        other = make_audit_watch_spec("other-watch").spec
        r = self.observe(previous=first, spec=other,
                         at=NOW + 51)
        self.assertFalse(r.ok)
        self.assertIn("previous_watch_mismatch",
                      r.blockers)
        r = observe_delivery_audit(
            self.wspec, {"x": SECRET}, observed_at=NOW + 50)
        self.assertFalse(r.ok)
        self.assertNotIn(SECRET, json.dumps(r.as_dict()))

    def test_import_export_watch_strict(self):
        first = self.observe().receipt
        text = export_audit_watch_json(first)
        back = import_audit_watch_receipt(text)
        self.assertTrue(back.ok, back.blockers)
        self.assertEqual(back.receipt, first)
        self.assertFalse(import_audit_watch_receipt(
            '{"a": 1, "a": 2}').ok)


class CliDocsTests(Fixture):
    def test_cli_audit_verify_observe_no_send(self):
        with tempfile.TemporaryDirectory() as td:
            td = pathlib.Path(td)
            (td / "spec.json").write_text(
                json.dumps(self.spec))
            (td / "chain.json").write_text(
                json.dumps(self.chain))
            (td / "watch.json").write_text(
                json.dumps(self.watch))
            (td / "audit.json").write_text(
                json.dumps(self.audit_receipt))
            (td / "wspec.json").write_text(
                json.dumps(self.wspec))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = main(["--spec-json",
                           str(td / "spec.json"),
                           "--chain-json",
                           str(td / "chain.json"),
                           "--watch-receipt-json",
                           str(td / "watch.json"),
                           "--now", str(NOW + 42)])
            self.assertEqual(rc, 0, out.getvalue())
            self.assertIn("sender_called=false",
                          out.getvalue())
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = main(["--spec-json",
                           str(td / "spec.json"),
                           "--chain-json",
                           str(td / "chain.json"),
                           "--watch-receipt-json",
                           str(td / "watch.json"),
                           "--audit-json",
                           str(td / "audit.json")])
            self.assertEqual(rc, 0, out.getvalue())
            self.assertIn("delivery_audit_verify_ok=true",
                          out.getvalue())
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = main(["--watch-spec-json",
                           str(td / "wspec.json"),
                           "--observe-audit-json",
                           str(td / "audit.json"),
                           "--now", str(NOW + 50)])
            self.assertEqual(rc, 0, out.getvalue())
            self.assertIn("sender_called=false",
                          out.getvalue())
            for flag in ("--send", "--apply", "--write",
                         "--plan"):
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    with self.assertRaises(SystemExit):
                        main(["--spec-json",
                              str(td / "spec.json"),
                              "--chain-json",
                              str(td / "chain.json"), flag])

    def test_docs_over_10kb_census_unchanged(self):
        root = pathlib.Path(__file__).resolve().parents[1]
        doc_rel = (
            "docs/SCP_AW_DELIVERY_AW_DELIVERY_AUDIT_WATCH_"
            "DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_"
            "DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_"
            "DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_"
            "DELIVERY_AUDIT.md")
        for rel in ("README.md", "docs/SUITE_RUNTIME.md",
                    "ARCHITECTURE.md", doc_rel):
            data = (root / rel).read_bytes()
            self.assertGreater(len(data), 10240, rel)
        census = (root / "tests/registry_census.py") \
            .read_text()
        self.assertIn("SCHEMA_DELEGATED_BASELINE_TOOLS = 16",
                      census)
        self.assertIn(
            "SCHEMA_DELEGATED_BASELINE_PARAMS = 171", census)
        self.assertIn('"undeclared_delegated": None', census)
        doc = (root / doc_rel).read_text()
        self.assertIn("1187", doc)
        self.assertIn("16/171", doc)
        self.assertIn("PR #728", doc)


if __name__ == "__main__":
    unittest.main()
