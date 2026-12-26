"""Ceiling-pin delivery audit-watch delivery audit-watch
delivery audit-watch delivery audit-watch delivery
audit-watch delivery audit (stacked on PR #667).

Proves read-only audit + verify over the PR #667 injected-
sender delivery chain: hash recomputation, completeness,
dedupe/cooldown, recipient-breach flag re-derived from
codes, breach count and count total together (count/code exact
agreement, ack never clears it), payload counts present-
or-null-unknown bounded and code-consistent, below-
threshold count and count-total deltas int-or-null
never zero-filled, count totals re-derived,
fixture-as-live and ack-as-fixed critical, closed
findings, secret refusal un-echoed, CLI verify-only,
census 1187 ceiling None baseline 16/171.
"""
from __future__ import annotations
import contextlib, copy, hashlib, io, json, os, pathlib, tempfile, unittest
from nomorals.tools.ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery import attempt_delivery, plan_delivery
from nomorals.tools.ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit import (
    AUDIT_FINDINGS, COUNT_FIELDS, CRITICAL_FINDINGS,
    MAX_AUDIT_RECEIPTS, audit_delivery_chain,
    export_delivery_audit_json, import_delivery_audit,
    is_known_audit_blocker, main, render_delivery_audit,
    verify_delivery_audit)
from tests.test_ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch import NOW
from tests.test_ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery import RECIPIENT, _planned
SECRET = "api_key=" + "x" * 24
DELTAS = ("recipient_breach_delta_named",
          "partial_retry_pending_delta_named",
          "payload_counts_present_delta_named",
          "payload_counts_unknown_delta_named")
TOTAL_DELTAS = ("recipient_breach_count_total_delta_named",
          "payload_counts_present_total_delta_named",
          "payload_counts_unknown_total_delta_named",
          "count_delta_named_delta_named",
          "count_total_delta_named_delta_named",
          "count_total_delta_delta_named_delta_named",
          "count_total_delta_delta_delta_named_delta_named")
def _reseal(body, field="receipt_sha256"):
    body = {k: v for k, v in body.items() if k != field}
    body[field] = hashlib.sha256(json.dumps(
        body, sort_keys=True,
        separators=(",", ":")).encode()).hexdigest()
    return body
def _reseal_chain(chain):
    prev = None; out = []
    for row in chain:
        row = copy.deepcopy(row)
        row["prev_receipt_sha256"] = prev
        row["payload_sha256"] = hashlib.sha256(json.dumps(
            row["payload"], sort_keys=True,
            separators=(",", ":")).encode()).hexdigest()
        row = _reseal(row); prev = row["receipt_sha256"]
        out.append(row)
    return out
def _acked_chain(**kw):
    spec, watch, planned = _planned()
    done = attempt_delivery(
        spec, watch, planned.chain,
        sender=lambda env: {"status": "acked",
                            "proof": "received",
                            "ack_ref": "ack-1"},
        authorize=True, now=NOW + 21, **kw)
    assert done.outcome == "acked", done.blockers
    return spec, watch, list(done.chain)
def _codes(r):
    return {f["code"] for f in r.findings}
class CleanAuditTests(unittest.TestCase):
    def test_clean_acked_chain_verify_rederives(self):
        spec, watch, chain = _acked_chain()
        r = audit_delivery_chain(spec, chain,
            watch_receipt=watch, now=NOW + 22)
        self.assertTrue(r.ok, r.blockers)
        self.assertEqual(r.verdict, "clean", r.findings)
        self.assertTrue(r.valid)
        c = r.audit["counts"]
        self.assertEqual(c["acked"], 1)
        self.assertEqual(c["proof_received"], 1)
        self.assertEqual(c["proof_acked"], 0)
        self.assertGreaterEqual(c["payload_counts_present"], 1)
        self.assertEqual(c["payload_counts_unknown"], 0)
        self.assertEqual(c["recipient_breach_named"], 0)
        self.assertEqual(set(c), set(COUNT_FIELDS))
        for k in ("recipient_breach_count_total",
                  "payload_counts_present_total",
                  "payload_counts_unknown_total",
                  "count_delta_named"):
            self.assertIn(k, c)
        h = r.audit["honesty"]
        self.assertFalse(h["built_in_send"])
        self.assertFalse(h["ack_means_fixed"])
        self.assertTrue(h["recipient_breach_never_cleared_by_ack"])
        self.assertTrue(h["count_deltas_null_unknown_never_zero_filled"])
        self.assertTrue(h["breach_count_and_code_agree_exactly"])
        self.assertTrue(h["count_totals_rederived_not_trusted"])
        self.assertTrue(
            h["count_total_deltas_null_unknown_never_zero_filled"])
        self.assertIn("count_total_delta_named", c)
        v = verify_delivery_audit(r.audit, spec, chain,
                                  watch_receipt=watch)
        self.assertTrue(v.ok, v.blockers); self.assertTrue(v.valid)
        text = render_delivery_audit(r)
        self.assertIn("sender_called=false", text)
        self.assertIn("ack_means_fixed=false", text)
        self.assertIn("count_delta_named=", text)
        self.assertIn("count_total_delta_named=", text)
        self.assertNotIn(RECIPIENT, json.dumps(r.as_dict()))
    def test_empty_chain_named_info(self):
        spec, _w, _p = _planned()
        r = audit_delivery_chain(spec, [], now=NOW)
        self.assertTrue(r.ok)
        self.assertIn("chain_empty_named", _codes(r))
        self.assertEqual(r.audit["counts"]["receipts"], 0)
    def test_fixture_chain_never_live(self):
        spec, watch, _planned_obj = _planned()
        planned = plan_delivery(spec, watch, "chat",
            recipient_ref=RECIPIENT, now=NOW + 20,
            mode="fixture")
        assert planned.ok, planned.blockers
        done = attempt_delivery(spec, watch, planned.chain,
            mode="fixture",
            sender=lambda env: {"status": "acked",
                                "proof": "acked",
                                "ack_ref": "fx-1"},
            authorize=True, now=NOW + 21)
        r = audit_delivery_chain(spec, list(done.chain),
            watch_receipt=watch, now=NOW + 22)
        self.assertGreater(r.audit["counts"]["fixture_receipts"], 0)
        self.assertEqual(r.audit["counts"]["proof_acked"], 0)
        self.assertNotIn("fixture_as_live", _codes(r))
class PayloadNamingAuditTests(unittest.TestCase):
    def test_breach_named_counted_not_cleared(self):
        spec, watch, chain = _acked_chain()
        forged = copy.deepcopy(chain)
        for row in forged:
            row["payload"]["finding_codes"] = sorted(set(
                row["payload"]["finding_codes"]) |
                {"recipient_not_allowlisted",
                  "recipient_breach_named"})
            row["payload"]["recipient_breach_named"] = True
            if isinstance(row["payload"].get("counts"), dict):
                row["payload"]["counts"]["recipient_breach_named"] = 1
        r = audit_delivery_chain(spec, _reseal_chain(forged),
                                 now=NOW + 22)
        self.assertIn("recipient_breach_named", _codes(r))
        self.assertNotIn("recipient_breach_flag_mismatch", _codes(r))
        self.assertNotIn("recipient_breach_count_mismatch", _codes(r))
        self.assertGreaterEqual(
            r.audit["counts"]["recipient_breach_count_total"], 1)
        self.assertEqual(r.audit["counts"]["acked"], 1)
        self.assertFalse(r.valid)
    def test_breach_flag_dropped_flagged(self):
        spec, watch, chain = _acked_chain()
        forged = copy.deepcopy(chain)
        for row in forged:
            row["payload"]["finding_codes"] = sorted(set(
                row["payload"]["finding_codes"]) |
                {"recipient_mask_mismatch"})
            row["payload"]["recipient_breach_named"] = False
        r = audit_delivery_chain(spec, _reseal_chain(forged),
                                 now=NOW + 22)
        self.assertIn("recipient_breach_flag_mismatch", _codes(r))
        self.assertIn("recipient_breach_named", _codes(r))
    def test_breach_count_without_code_flagged(self):
        spec, watch, chain = _acked_chain()
        forged = copy.deepcopy(chain)
        for row in forged:
            if isinstance(row["payload"].get("counts"), dict):
                row["payload"]["counts"]["recipient_breach_named"] = 2
            row["payload"]["recipient_breach_named"] = True
            row["payload"]["finding_codes"] = [
                c for c in row["payload"]["finding_codes"]
                if c != "recipient_breach_named"]
        r = audit_delivery_chain(spec, _reseal_chain(forged),
                                 now=NOW + 22)
        self.assertIn("recipient_breach_count_mismatch", _codes(r))
        self.assertIn("recipient_breach_named", _codes(r))
    def test_payload_counts_bound_and_code_flagged(self):
        spec, watch, chain = _acked_chain()
        forged = copy.deepcopy(chain)
        for row in forged:
            c = row["payload"].get("counts")
            if isinstance(c, dict):
                c["payload_counts_present"] = c["receipts"] + 5
                c["payload_counts_unknown"] = 1
            row["payload"]["finding_codes"] = [
                x for x in row["payload"]["finding_codes"]
                if x != "payload_counts_unknown_named"]
        r = audit_delivery_chain(spec, _reseal_chain(forged),
                                 now=NOW + 22)
        self.assertIn("payload_counts_bound_mismatch", _codes(r))
        self.assertIn("payload_counts_code_mismatch", _codes(r))
    def test_count_delta_bool_and_null_counts_flagged(self):
        spec, watch, chain = _acked_chain()
        forged = copy.deepcopy(chain)
        for row in forged:
            row["payload"]["recipient_breach_delta_named"] = True
        r = audit_delivery_chain(spec, _reseal_chain(forged),
                                 now=NOW + 22)
        self.assertIn("count_delta_inconsistent", _codes(r))
        forged2 = copy.deepcopy(chain)
        for row in forged2:
            row["payload"]["counts"] = None
            row["payload"]["dead_letters"] = None
            row["payload"]["ack_rate"] = None
            row["payload"]["recipient_breach_delta_named"] = 1
        r2 = audit_delivery_chain(spec, _reseal_chain(forged2),
                                  now=NOW + 22)
        self.assertIn("count_delta_inconsistent", _codes(r2))
        self.assertIn("payload_counts_unknown_named", _codes(r2))
    def test_payload_counts_null_unknown_named_info(self):
        spec, watch, chain = _acked_chain()
        forged = copy.deepcopy(chain)
        for row in forged:
            row["payload"]["counts"] = None
            row["payload"]["dead_letters"] = None
            row["payload"]["ack_rate"] = None
            for d in DELTAS + TOTAL_DELTAS:
                row["payload"][d] = None
            codes = set(row["payload"]["finding_codes"])
            row["payload"]["recipient_breach_named"] = bool(
                {"recipient_not_allowlisted",
                  "recipient_mask_mismatch",
                  "recipient_breach_named"} & codes)
        r = audit_delivery_chain(spec, _reseal_chain(forged),
                                 now=NOW + 22)
        self.assertIn("payload_counts_unknown_named", _codes(r))
        self.assertNotIn("payload_counts_inconsistent", _codes(r))
        self.assertNotIn("count_delta_inconsistent", _codes(r))
        self.assertNotIn("count_total_delta_inconsistent",
                         _codes(r))
        self.assertGreaterEqual(
            r.audit["counts"]["payload_counts_unknown"], 1)
    def test_payload_counts_inconsistent_rehashed(self):
        spec, watch, chain = _acked_chain()
        forged = copy.deepcopy(chain)
        for row in forged:
            if isinstance(row["payload"].get("counts"), dict):
                row["payload"]["counts"]["dead_letter"] += 3
        r = audit_delivery_chain(spec, _reseal_chain(forged),
                                 now=NOW + 22)
        self.assertIn("payload_counts_inconsistent", _codes(r))
    def test_payload_field_set_mismatch(self):
        spec, watch, chain = _acked_chain()
        forged = copy.deepcopy(chain)
        for row in forged:
            row["payload"]["extra_free_text"] = "hello"
        r = audit_delivery_chain(spec, _reseal_chain(forged),
                                 now=NOW + 22)
        self.assertIn("payload_field_set_mismatch", _codes(r))
class CompletenessTests(unittest.TestCase):
    def test_planned_without_attempt_named(self):
        spec, watch, planned = _planned()
        r = audit_delivery_chain(spec, list(planned.chain),
            watch_receipt=watch, now=NOW + 21)
        self.assertIn("planned_without_attempt", _codes(r))
        self.assertEqual(r.audit["counts"]["partial_deliveries"], 1)
    def test_partial_never_acked(self):
        spec, watch, planned = _planned()
        done = attempt_delivery(spec, watch, planned.chain,
            sender=lambda env: {"status": "partial",
                                "proof": "received",
                                "ack_ref": "part-1",
                                "retryable": True},
            authorize=True, now=NOW + 21)
        self.assertEqual(done.outcome, "partial")
        r = audit_delivery_chain(spec, list(done.chain),
            watch_receipt=watch, now=NOW + 22)
        self.assertIn("partial_retry_pending_named", _codes(r))
        self.assertEqual(r.audit["counts"]["partial"], 1)
        self.assertEqual(r.audit["counts"]["acked"], 0)
        due = done.chain[-1]["next_retry_at"]
        overdue = audit_delivery_chain(spec, list(done.chain),
            watch_receipt=watch, now=due + 1)
        self.assertIn("partial_retry_overdue_unattempted",
                      _codes(overdue))
    def test_hash_tamper_ack_as_fixed_critical(self):
        spec, watch, chain = _acked_chain()
        forged = copy.deepcopy(chain)
        forged[-1]["ack_means_fixed"] = True
        r = audit_delivery_chain(spec, forged,
            watch_receipt=watch, now=NOW + 22)
        self.assertIn("receipt_hash_mismatch", _codes(r))
        self.assertIn("ack_as_fixed", _codes(r))
        self.assertTrue({"ack_as_fixed", "fixture_as_live"}
                        <= set(CRITICAL_FINDINGS))
        self.assertEqual(r.verdict, "invalid")
    def test_secret_refused_un_echoed_caps_named(self):
        spec, watch, chain = _acked_chain()
        poisoned = copy.deepcopy(chain)
        poisoned[0]["note"] = SECRET
        r = audit_delivery_chain(spec, poisoned,
            watch_receipt=watch, now=NOW + 22)
        self.assertFalse(r.ok)
        self.assertIn("secret_like_input_refused", r.blockers)
        self.assertNotIn(SECRET, json.dumps(r.as_dict()))
        over = audit_delivery_chain(
            spec, chain * (MAX_AUDIT_RECEIPTS + 1), now=NOW)
        self.assertIn("chain_too_large_refused_not_truncated",
                      over.blockers)
        self.assertTrue(all(is_known_audit_blocker(b)
                            for b in over.blockers))
    def test_verify_import_export_forged_audit(self):
        spec, watch, chain = _acked_chain()
        r = audit_delivery_chain(spec, chain,
            watch_receipt=watch, now=NOW + 22)
        exported = export_delivery_audit_json(r.audit)
        self.assertIsNotNone(exported)
        self.assertTrue(import_delivery_audit(exported).ok)
        forged = copy.deepcopy(r.audit)
        forged["counts"]["acked"] = 99
        forged = _reseal(forged, "audit_sha256")
        v = verify_delivery_audit(forged, spec, chain,
                                  watch_receipt=watch)
        self.assertFalse(v.ok); self.assertTrue(v.blockers)
        dup = import_delivery_audit('{"a":1,"a":2}')
        self.assertIn("import_duplicate_json_keys", dup.blockers)
    def test_cli_verify_only_no_send(self):
        spec, watch, chain = _acked_chain()
        with tempfile.TemporaryDirectory() as tmp:
            paths = {}
            for name, obj in (("spec", spec), ("chain", chain),
                              ("watch", watch)):
                path = os.path.join(tmp, name + ".json")
                with open(path, "w", encoding="utf-8") as fh:
                    json.dump(obj, fh)
                paths[name] = path
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(["--spec-json", paths["spec"],
                    "--chain-json", paths["chain"],
                    "--watch-receipt-json", paths["watch"],
                    "--now", str(NOW + 22)])
            self.assertEqual(code, 0, out.getvalue())
            self.assertIn("sender_called=false", out.getvalue())
            for flag in ("--send", "--plan", "--make-spec"):
                with contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit):
                        main(["--spec-json", paths["spec"],
                              "--chain-json", paths["chain"], flag])
    def test_docs_over_10kb_census_unchanged(self):
        root = os.path.dirname(os.path.dirname(
            os.path.abspath(__file__)))
        root = os.path.dirname(os.path.dirname(
            os.path.abspath(__file__)))
        for name in ("README.md", "ARCHITECTURE.md",
                     os.path.join("docs", "SUITE_RUNTIME.md"),
                     os.path.join("docs", "SCP_AW_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_AUDIT_WATCH_DELIVERY_AUDIT.md")):
            self.assertGreater(
                os.path.getsize(os.path.join(root, name)),
                10240, name)
        with open(os.path.join(root, "tests",
                  "registry_census.py"), encoding="utf-8") as fh:
            census = fh.read()
        self.assertIn("TOOL_CENSUS = 1187", census)
        self.assertIn('"undeclared_delegated": None', census)
        for code in ("recipient_breach_count_mismatch",
                     "count_delta_inconsistent",
                     "count_totals_inconsistent",
                     "count_total_delta_inconsistent",
                     "payload_counts_bound_mismatch"):
            self.assertIn(code, AUDIT_FINDINGS)

class CountTotalsAuditTests(unittest.TestCase):
    """PR #667 delta audited: count totals re-derived,
    breach total ack never clears, total deltas
    int-or-null never zero-filled."""
    def test_breach_total_flag_dropped_flagged(self):
        spec, watch, chain = _acked_chain()
        forged = copy.deepcopy(chain)
        for row in forged:
            c = row["payload"].get("counts")
            if isinstance(c, dict):
                c["recipient_breach_named"] = 0
                c["recipient_breach_count_total"] = 2
            row["payload"]["recipient_breach_named"] = False
            row["payload"]["finding_codes"] = [
                x for x in row["payload"]["finding_codes"]
                if x not in ("recipient_not_allowlisted",
                             "recipient_mask_mismatch",
                             "recipient_breach_named")]
        r = audit_delivery_chain(spec, _reseal_chain(forged),
                                 now=NOW + 22)
        self.assertIn("recipient_breach_flag_mismatch",
                      _codes(r))
        self.assertIn("recipient_breach_named", _codes(r))
        self.assertIn("count_totals_inconsistent", _codes(r))
        self.assertEqual(r.audit["counts"]["acked"], 1)
        self.assertFalse(r.valid)
    def test_count_totals_inconsistent_flagged(self):
        spec, watch, chain = _acked_chain()
        forged = copy.deepcopy(chain)
        for row in forged:
            c = row["payload"].get("counts")
            if isinstance(c, dict):
                c["payload_counts_unknown"] = 0
                c["payload_counts_unknown_total"] = 3
                c["count_delta_named"] = c["receipts"] + 1
            row["payload"]["finding_codes"] = [
                x for x in row["payload"]["finding_codes"]
                if x != "payload_counts_unknown_named"]
        r = audit_delivery_chain(spec, _reseal_chain(forged),
                                 now=NOW + 22)
        self.assertIn("count_totals_inconsistent", _codes(r))
    def test_total_delta_bool_and_null_counts_flagged(self):
        spec, watch, chain = _acked_chain()
        forged = copy.deepcopy(chain)
        for row in forged:
            row["payload"][
                "recipient_breach_count_total_delta_named"] = True
        r = audit_delivery_chain(spec, _reseal_chain(forged),
                                 now=NOW + 22)
        self.assertIn("count_total_delta_inconsistent",
                      _codes(r))
        forged2 = copy.deepcopy(chain)
        for row in forged2:
            row["payload"]["counts"] = None
            row["payload"]["dead_letters"] = None
            row["payload"]["ack_rate"] = None
            for d in DELTAS:
                row["payload"][d] = None
            row["payload"][
                "count_delta_named_delta_named"] = 1
        r2 = audit_delivery_chain(spec, _reseal_chain(forged2),
                                  now=NOW + 22)
        self.assertIn("count_total_delta_inconsistent",
                      _codes(r2))
        self.assertIn("payload_counts_unknown_named",
                      _codes(r2))
    def test_total_delta_named_tallied(self):
        spec, watch, chain = _acked_chain()
        forged = copy.deepcopy(chain)
        for row in forged:
            row["payload"][
                "payload_counts_present_total_delta_named"] = 1
        r = audit_delivery_chain(spec, _reseal_chain(forged),
                                 now=NOW + 22)
        self.assertNotIn("count_total_delta_inconsistent",
                         _codes(r))
        self.assertGreaterEqual(
            r.audit["counts"]["count_total_delta_named"], 1)

class CountTotalDeltaDeltaAuditTests(unittest.TestCase):
    """PR #667 delta audited: count_total_delta_named
    bounded by receipts, its below-threshold delta
    int-or-null never zero-filled, breach ack never
    clears, resealed forgeries flagged by name."""

    def test_clean_chain_tallies_delta_delta(self):
        spec, watch, chain = _acked_chain()
        r = audit_delivery_chain(spec, chain,
            watch_receipt=watch, now=NOW + 22)
        self.assertTrue(r.ok, r.blockers)
        c = r.audit["counts"]
        self.assertIn("count_total_delta_delta_named", c)
        self.assertLessEqual(
            c["count_total_delta_delta_named"],
            c["receipts"])
        h = r.audit["honesty"]
        self.assertTrue(h[
            "count_total_delta_named_bounded_by_receipts"])
        self.assertTrue(h[
            "count_total_delta_delta_null_unknown_"
            "never_zero_filled"])
        self.assertIn("count_total_delta_delta_inconsistent",
                      AUDIT_FINDINGS)
        text = render_delivery_audit(r)
        self.assertIn("count_total_delta_delta_named=", text)
        self.assertIn("sender_called=false", text)
        v = verify_delivery_audit(r.audit, spec, chain,
                                  watch_receipt=watch)
        self.assertTrue(v.ok, v.blockers)

    def test_resealed_inflated_count_total_delta_flagged(self):
        spec, watch, chain = _acked_chain()
        forged = copy.deepcopy(chain)
        for row in forged:
            if isinstance(row.get("payload"), dict) and \
                    isinstance(row["payload"].get("counts"),
                               dict):
                row["payload"]["counts"][
                    "count_total_delta_named"] = 99
        forged = _reseal_chain(forged)
        r = audit_delivery_chain(spec, forged, now=NOW + 22)
        self.assertIn("count_totals_inconsistent", _codes(r))
        self.assertFalse(r.valid)

    def test_resealed_bool_delta_delta_flagged(self):
        spec, watch, chain = _acked_chain()
        forged = copy.deepcopy(chain)
        for row in forged:
            if isinstance(row.get("payload"), dict):
                row["payload"][
                    "count_total_delta_named_delta_named"] = True
        forged = _reseal_chain(forged)
        r = audit_delivery_chain(spec, forged, now=NOW + 22)
        self.assertIn("count_total_delta_delta_inconsistent",
                      _codes(r))
        self.assertFalse(r.valid)

    def test_delta_beside_null_counts_flagged(self):
        spec, watch, chain = _acked_chain()
        forged = copy.deepcopy(chain)
        for row in forged:
            if isinstance(row.get("payload"), dict):
                row["payload"]["counts"] = None
                row["payload"][
                    "count_total_delta_named_delta_named"] = 0
        forged = _reseal_chain(forged)
        r = audit_delivery_chain(spec, forged, now=NOW + 22)
        self.assertIn("count_total_delta_delta_inconsistent",
                      _codes(r))

    def test_secret_refused_no_echo_audit(self):
        spec, watch, chain = _acked_chain()
        forged = copy.deepcopy(chain)
        forged[-1]["note"] = SECRET
        r = audit_delivery_chain(spec, forged, now=NOW + 22)
        self.assertFalse(r.ok)
        self.assertNotIn(SECRET.split("=")[-1],
                         json.dumps(r.as_dict()))




class CountTotalDeltaDeltaDeltaAuditTests(unittest.TestCase):
    """PR #667 delta audited: count_total_delta_delta_named
    bounded by receipts, its below-threshold delta
    int-or-null never zero-filled, breach ack never
    clears, resealed forgeries flagged by name, no
    sender called, fixture never live."""

    def test_clean_chain_tallies_delta_delta_delta(self):
        spec, watch, chain = _acked_chain()
        r = audit_delivery_chain(spec, chain,
            watch_receipt=watch, now=NOW + 22)
        self.assertTrue(r.ok, r.blockers)
        c = r.audit["counts"]
        self.assertIn("count_total_delta_delta_delta_named", c)
        self.assertLessEqual(
            c["count_total_delta_delta_delta_named"],
            c["receipts"])
        h = r.audit["honesty"]
        self.assertTrue(h[
            "count_total_delta_delta_named_bounded_"
            "by_receipts"])
        self.assertTrue(h[
            "count_total_delta_delta_delta_null_"
            "unknown_never_zero_filled"])
        self.assertIn(
            "count_total_delta_delta_delta_inconsistent",
            AUDIT_FINDINGS)
        text = render_delivery_audit(r)
        self.assertIn(
            "count_total_delta_delta_delta_named=", text)
        self.assertIn("sender_called=false", text)
        self.assertIn("ack_means_fixed=false", text)
        v = verify_delivery_audit(r.audit, spec, chain,
                                  watch_receipt=watch)
        self.assertTrue(v.ok, v.blockers)

    def test_resealed_inflated_delta_delta_flagged(self):
        spec, watch, chain = _acked_chain()
        forged = copy.deepcopy(chain)
        for row in forged:
            if isinstance(row.get("payload"), dict) and \
                    isinstance(row["payload"].get("counts"),
                               dict):
                row["payload"]["counts"][
                    "count_total_delta_delta_named"] = 99
        forged = _reseal_chain(forged)
        r = audit_delivery_chain(spec, forged, now=NOW + 22)
        self.assertIn("count_totals_inconsistent", _codes(r))
        self.assertFalse(r.valid)

    def test_resealed_bool_delta_delta_delta_flagged(self):
        spec, watch, chain = _acked_chain()
        forged = copy.deepcopy(chain)
        for row in forged:
            if isinstance(row.get("payload"), dict):
                row["payload"][
                    "count_total_delta_delta_named_"
                    "delta_named"] = True
        forged = _reseal_chain(forged)
        r = audit_delivery_chain(spec, forged, now=NOW + 22)
        self.assertIn(
            "count_total_delta_delta_delta_inconsistent",
            _codes(r))
        self.assertFalse(r.valid)

    def test_delta_beside_null_counts_flagged(self):
        spec, watch, chain = _acked_chain()
        forged = copy.deepcopy(chain)
        for row in forged:
            if isinstance(row.get("payload"), dict):
                row["payload"]["counts"] = None
                row["payload"][
                    "count_total_delta_delta_named_"
                    "delta_named"] = 0
        forged = _reseal_chain(forged)
        r = audit_delivery_chain(spec, forged, now=NOW + 22)
        self.assertIn(
            "count_total_delta_delta_delta_inconsistent",
            _codes(r))

    def test_secret_and_docs_no_echo(self):
        spec, watch, chain = _acked_chain()
        forged = copy.deepcopy(chain)
        forged[-1]["note"] = SECRET
        r = audit_delivery_chain(spec, forged, now=NOW + 22)
        self.assertFalse(r.ok)
        self.assertNotIn(SECRET.split("=")[-1],
                         json.dumps(r.as_dict()))
        root = os.path.dirname(os.path.dirname(
            os.path.abspath(__file__)))
        for name in ("README.md", "ARCHITECTURE.md",
                     os.path.join("docs", "SUITE_RUNTIME.md"),
                     os.path.join("docs", "SCP_AW_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_AUDIT_WATCH_DELIVERY_AUDIT.md")):
            self.assertGreater(
                len(pathlib.Path(root, name).read_bytes()), 10240,
                name)
        doc = pathlib.Path(os.path.join("docs", "SCP_AW_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_AUDIT_WATCH_DELIVERY_AUDIT.md")).read_bytes()
        self.assertGreater(len(doc), 10240)
        self.assertIn(b"1187", doc)
        self.assertIn(b"CI-unproven", doc)


class CountTotalDeltaDeltaDeltaDeltaAuditTests(unittest.TestCase):
    """PR #667 delta audited: count_total_delta_delta_delta_named
    bounded by receipts, its below-threshold delta
    int-or-null never zero-filled, tallied as
    count_total_delta_delta_delta_delta_named, breach ack
    never clears, resealed forgeries flagged by name, no
    sender called, fixture never live, ack never fixed."""

    def test_clean_chain_tallies_delta_delta_delta_delta(self):
        spec, watch, chain = _acked_chain()
        r = audit_delivery_chain(spec, chain,
            watch_receipt=watch, now=NOW + 22)
        self.assertTrue(r.ok, r.blockers)
        c = r.audit["counts"]
        self.assertIn(
            "count_total_delta_delta_delta_delta_named", c)
        self.assertLessEqual(
            c["count_total_delta_delta_delta_delta_named"],
            c["receipts"])
        self.assertEqual(set(c), set(COUNT_FIELDS))
        h = r.audit["honesty"]
        self.assertTrue(h[
            "count_total_delta_delta_delta_named_bounded_"
            "by_receipts"])
        self.assertTrue(h[
            "count_total_delta_delta_delta_delta_null_"
            "unknown_never_zero_filled"])
        self.assertIn(
            "count_total_delta_delta_delta_delta_"
            "inconsistent", AUDIT_FINDINGS)
        text = render_delivery_audit(r)
        self.assertIn(
            "count_total_delta_delta_delta_delta_named=",
            text)
        self.assertIn("sender_called=false", text)
        self.assertIn("ack_means_fixed=false", text)
        v = verify_delivery_audit(r.audit, spec, chain,
                                  watch_receipt=watch)
        self.assertTrue(v.ok, v.blockers)

    def test_resealed_inflated_delta_delta_delta_flagged(self):
        spec, watch, chain = _acked_chain()
        forged = copy.deepcopy(chain)
        for row in forged:
            if isinstance(row.get("payload"), dict) and \
                    isinstance(row["payload"].get("counts"),
                               dict):
                row["payload"]["counts"][
                    "count_total_delta_delta_delta_named"] = 99
        forged = _reseal_chain(forged)
        r = audit_delivery_chain(spec, forged, now=NOW + 22)
        self.assertIn("count_totals_inconsistent", _codes(r))
        self.assertFalse(r.valid)

    def test_resealed_bool_delta4_flagged(self):
        spec, watch, chain = _acked_chain()
        forged = copy.deepcopy(chain)
        for row in forged:
            if isinstance(row.get("payload"), dict):
                row["payload"][
                    "count_total_delta_delta_delta_named_"
                    "delta_named"] = True
        forged = _reseal_chain(forged)
        r = audit_delivery_chain(spec, forged, now=NOW + 22)
        self.assertIn(
            "count_total_delta_delta_delta_delta_"
            "inconsistent", _codes(r))
        self.assertFalse(r.valid)

    def test_delta_beside_null_counts_flagged(self):
        spec, watch, chain = _acked_chain()
        forged = copy.deepcopy(chain)
        for row in forged:
            if isinstance(row.get("payload"), dict):
                row["payload"]["counts"] = None
                row["payload"][
                    "count_total_delta_delta_delta_named_"
                    "delta_named"] = 0
        forged = _reseal_chain(forged)
        r = audit_delivery_chain(spec, forged, now=NOW + 22)
        self.assertIn(
            "count_total_delta_delta_delta_delta_"
            "inconsistent", _codes(r))

    def test_secret_caps_and_docs_no_echo(self):
        spec, watch, chain = _acked_chain()
        forged = copy.deepcopy(chain)
        forged[-1]["note"] = SECRET
        r = audit_delivery_chain(spec, forged, now=NOW + 22)
        self.assertFalse(r.ok)
        self.assertIn("secret_like_input_refused", r.blockers)
        self.assertNotIn(SECRET.split("=")[-1],
                         json.dumps(r.as_dict()))
        over = audit_delivery_chain(
            spec, chain * (MAX_AUDIT_RECEIPTS + 1), now=NOW)
        self.assertIn("chain_too_large_refused_not_truncated",
                      over.blockers)
        root = os.path.dirname(os.path.dirname(
            os.path.abspath(__file__)))
        for name in ("README.md", "ARCHITECTURE.md",
                     os.path.join("docs", "SUITE_RUNTIME.md"),
                     os.path.join("docs", "SCP_AW_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_AUDIT_WATCH_DELIVERY_AUDIT.md")):
            self.assertGreater(
                os.path.getsize(os.path.join(root, name)),
                10240, name)
        doc = pathlib.Path(root, "docs", "SCP_AW_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_AUDIT_WATCH_DELIVERY_AUDIT.md").read_bytes()
        self.assertIn(b"1187", doc)
        self.assertIn(b"CI-unproven", doc)


if __name__ == "__main__":
    unittest.main()
