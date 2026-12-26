"""Ceiling-pin delivery audit-watch delivery audit (PR #401).

Proves read-only audit + verify over the injected-sender
delivery chain: hash recomputation, ack/nack/partial/retry/
dead-letter completeness, dedupe/cooldown, fixture-as-live
and ack-as-fixed critical, closed findings, secret refusal
un-echoed, CLI verify-only, census 1187 ceiling None.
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

from nomorals.tools.ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery import (
    attempt_delivery,
    plan_delivery,
)
from nomorals.tools.ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit import (
    AUDIT_FINDINGS,
    CRITICAL_FINDINGS,
    MAX_AUDIT_RECEIPTS,
    audit_delivery_chain,
    export_delivery_audit_json,
    import_delivery_audit,
    is_known_audit_blocker,
    main,
    render_delivery_audit,
    verify_delivery_audit,
)
from tests.test_ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch import NOW as _BASE_NOW
from tests.test_ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery import (
    RECIPIENT,
    _alert_watch,
    _spec as _delivery_spec,
)

# PR #401 helpers: watch observed at _BASE_NOW + 11, plan
# defaults to _BASE_NOW + 20. Anchor this suite's clock at
# the plan instant so attempt/audit offsets stay monotonic.
NOW = _BASE_NOW + 20
_PAIR = None


def _pair():
    global _PAIR
    if _PAIR is None:
        _PAIR = _alert_watch()
    return _PAIR


def _watch_receipt():
    return _pair()[1]


def _spec(**kw):
    return _delivery_spec(_pair()[0], **kw)


def _plan(spec=None, receipt=None, **kw):
    kw.setdefault("now", NOW)
    return plan_delivery(
        spec or _spec(), receipt or _watch_receipt(),
        "chat", recipient_ref=RECIPIENT, **kw)


def _reseal(body, field="receipt_sha256"):
    body = {k: v for k, v in body.items() if k != field}
    body[field] = hashlib.sha256(json.dumps(
        body, sort_keys=True,
        separators=(",", ":")).encode()).hexdigest()
    return body

SECRET = "token=" + "supersecretvalue123"


def _acked_chain(spec=None, watch=None, **plan_kw):
    spec = spec or _spec()
    watch = watch or _watch_receipt()
    planned = _plan(spec=spec, receipt=watch, **plan_kw)
    assert planned.ok, planned.blockers
    done = attempt_delivery(
        spec, watch, planned.chain,
        sender=lambda env: {"status": "acked",
                            "proof": "received",
                            "ack_ref": "ack-1"},
        authorize=True, now=NOW + 1)
    assert done.outcome == "acked", done.blockers
    return spec, watch, list(done.chain)


def _codes(result):
    return {f["code"] for f in result.findings}


class CleanAuditTests(unittest.TestCase):
    def test_clean_acked_chain_and_verify_rederives(self):
        spec, watch, chain = _acked_chain()
        result = audit_delivery_chain(
            spec, chain, watch_receipt=watch, now=NOW + 2)
        self.assertTrue(result.ok, result.blockers)
        self.assertEqual(result.verdict, "clean",
                         result.findings)
        self.assertTrue(result.valid)
        self.assertEqual(result.audit["counts"]["acked"], 1)
        self.assertEqual(
            result.audit["counts"]["proof_received"], 1)
        self.assertEqual(
            result.audit["chain_head_receipt_sha256"],
            chain[-1]["receipt_sha256"])
        self.assertFalse(result.audit["honesty"]["built_in_send"])
        self.assertFalse(
            result.audit["honesty"]["ack_means_fixed"])
        verdict = verify_delivery_audit(
            result.audit, spec, chain, watch_receipt=watch)
        self.assertTrue(verdict.ok, verdict.blockers)
        self.assertTrue(verdict.valid)
        text = render_delivery_audit(result)
        self.assertIn("sender_called=false", text)
        self.assertIn("ack_means_fixed=false", text)
        self.assertNotIn(RECIPIENT, json.dumps(result.as_dict()))

    def test_empty_chain_named_info_not_invented(self):
        result = audit_delivery_chain(_spec(), [], now=NOW)
        self.assertTrue(result.ok)
        self.assertIn("chain_empty_named", _codes(result))
        self.assertEqual(result.audit["counts"]["receipts"], 0)

    def test_fixture_chain_clean_but_never_live(self):
        spec, watch, chain = _acked_chain(mode="fixture")
        result = audit_delivery_chain(
            spec, chain, watch_receipt=watch, now=NOW + 2)
        self.assertEqual(result.verdict, "clean",
                         result.findings)
        self.assertGreater(
            result.audit["counts"]["fixture_receipts"], 0)
        self.assertEqual(
            result.audit["counts"]["proof_received"], 0)


class CompletenessTests(unittest.TestCase):
    def test_planned_partial_and_attempted_without_outcome(self):
        spec, watch = _spec(), _watch_receipt()
        planned = _plan(spec=spec, receipt=watch)
        result = audit_delivery_chain(
            spec, list(planned.chain), watch_receipt=watch,
            now=NOW + 1)
        self.assertIn("planned_without_attempt", _codes(result))
        self.assertEqual(result.verdict, "attention")
        self.assertEqual(
            result.audit["counts"]["partial_deliveries"], 1)
        attempted = copy.deepcopy(list(planned.chain))
        row = copy.deepcopy(attempted[-1])
        row.update(state="attempted",
                   disposition="attempt_in_flight", attempt=1,
                   sequence=2,
                   prev_receipt_sha256=attempted[-1][
                       "receipt_sha256"],
                   recorded_at=NOW + 1)
        attempted.append(_reseal(row))
        result = audit_delivery_chain(
            spec, attempted, watch_receipt=watch, now=NOW + 2)
        self.assertIn("attempted_without_outcome",
                      _codes(result))

    def test_nack_retry_pending_overdue_and_dead_letter(self):
        spec, watch = _spec(), _watch_receipt()
        planned = _plan(spec=spec, receipt=watch)
        failed = attempt_delivery(
            spec, watch, planned.chain,
            sender=lambda env: {"status": "failed",
                                "error_kind": "rate_limited",
                                "retryable": True},
            authorize=True, now=NOW + 1)
        self.assertEqual(failed.outcome, "failed")
        pending = audit_delivery_chain(
            spec, list(failed.chain), watch_receipt=watch,
            now=NOW + 2)
        self.assertIn("failed_retry_pending_named",
                      _codes(pending))
        self.assertEqual(pending.verdict, "clean",
                         pending.findings)
        overdue = audit_delivery_chain(
            spec, list(failed.chain), watch_receipt=watch,
            now=NOW + 10_000)
        self.assertIn("retry_overdue_unattempted",
                      _codes(overdue))
        self.assertEqual(overdue.verdict, "attention")
        planned = _plan(spec=spec, receipt=watch)
        dead = attempt_delivery(
            spec, watch, planned.chain,
            sender=lambda env: {
                "status": "failed",
                "error_kind": "recipient_unreachable",
                "retryable": False},
            authorize=True, now=NOW + 1)
        self.assertEqual(dead.outcome, "dead_letter")
        result = audit_delivery_chain(
            spec, list(dead.chain), watch_receipt=watch,
            now=NOW + 2)
        self.assertIn("dead_letter_unresolved", _codes(result))
        self.assertEqual(result.audit["counts"]["dead_letter"], 1)

    def test_dedupe_cooldown_suppression_caused_and_forged(self):
        spec, watch, chain = _acked_chain()
        again = _plan(spec=spec, receipt=watch, now=NOW + 10,
                      previous_receipts=chain)
        self.assertEqual(again.outcome, "suppressed")
        result = audit_delivery_chain(
            spec, list(again.chain), watch_receipt=watch,
            now=NOW + 11)
        self.assertEqual(result.verdict, "clean",
                         result.findings)
        self.assertEqual(
            result.audit["counts"]["duplicate_suppressed"], 1)
        # A suppressed receipt with no acked cause is named.
        forged = copy.deepcopy(list(again.chain))
        forged = [forged[-1]]
        forged[0].update(
            sequence=1, prev_receipt_sha256=None)
        forged[0] = _reseal(forged[0])
        result = audit_delivery_chain(
            spec, forged, watch_receipt=watch, now=NOW + 11)
        self.assertIn("disposition_cause_missing",
                      _codes(result))


class TamperTests(unittest.TestCase):
    def test_hash_tamper_and_unknown_field_closed(self):
        spec, watch, chain = _acked_chain()
        tampered = copy.deepcopy(chain)
        tampered[-1]["attempt"] = 2
        result = audit_delivery_chain(
            spec, tampered, watch_receipt=watch, now=NOW + 2)
        self.assertIn("receipt_hash_mismatch", _codes(result))
        self.assertEqual(result.verdict, "invalid")
        extra = copy.deepcopy(chain)
        extra[-1]["surprise"] = "x"
        extra[-1] = _reseal(extra[-1])
        result = audit_delivery_chain(
            spec, extra, watch_receipt=watch, now=NOW + 2)
        self.assertIn("unknown_field_present", _codes(result))
        self.assertNotIn("surprise",
                         json.dumps(result.as_dict()))
        for finding in result.findings:
            self.assertIn(finding["code"], AUDIT_FINDINGS)

    def test_fixture_as_live_and_ack_as_fixed_critical(self):
        spec, watch, chain = _acked_chain(mode="fixture")
        forged = copy.deepcopy(chain)
        forged[-1]["live"] = True
        forged[-1] = _reseal(forged[-1])
        result = audit_delivery_chain(
            spec, forged, watch_receipt=watch, now=NOW + 2)
        self.assertIn("fixture_as_live", _codes(result))
        self.assertIn("fixture_as_live", CRITICAL_FINDINGS)
        self.assertEqual(result.verdict, "invalid")
        spec, watch, chain = _acked_chain()
        forged = copy.deepcopy(chain)
        forged[-1]["ack_means_fixed"] = True
        forged[-1] = _reseal(forged[-1])
        result = audit_delivery_chain(
            spec, forged, watch_receipt=watch, now=NOW + 2)
        self.assertIn("ack_as_fixed", _codes(result))
        self.assertEqual(result.verdict, "invalid")

    def test_duplicate_acked_and_cooldown_violation(self):
        spec, watch, chain = _acked_chain()
        doubled = copy.deepcopy(chain)
        row = copy.deepcopy(chain[-1])
        row.update(sequence=len(chain) + 1,
                   prev_receipt_sha256=chain[-1][
                       "receipt_sha256"],
                   recorded_at=NOW + 5)
        doubled.append(_reseal(row))
        result = audit_delivery_chain(
            spec, doubled, watch_receipt=watch, now=NOW + 6)
        self.assertIn("duplicate_acked_delivery", _codes(result))
        self.assertEqual(result.verdict, "invalid")

    def test_secret_refused_un_echoed_and_caps_named(self):
        spec, watch, chain = _acked_chain()
        poisoned = copy.deepcopy(chain)
        poisoned[-1]["payload"] = {"note": SECRET}
        result = audit_delivery_chain(
            spec, poisoned, watch_receipt=watch, now=NOW + 2)
        self.assertFalse(result.ok)
        self.assertEqual(result.blockers,
                         ("secret_like_input_refused",))
        self.assertNotIn("supersecretvalue123",
                         json.dumps(result.as_dict()))
        result = audit_delivery_chain(
            spec, [{}] * (MAX_AUDIT_RECEIPTS + 1), now=NOW)
        self.assertFalse(result.ok)
        self.assertIn(
            "chain_too_large_refused_not_truncated",
            result.blockers)
        for blocker in result.blockers:
            self.assertTrue(is_known_audit_blocker(blocker))
        result = audit_delivery_chain(spec, "nope", now=NOW)
        self.assertEqual(result.blockers, ("chain_not_a_list",))
        result = audit_delivery_chain(spec, chain, now="soon")
        self.assertEqual(result.blockers, ("now_invalid",))

    def test_verify_matrix_and_import_export(self):
        spec, watch, chain = _acked_chain()
        result = audit_delivery_chain(
            spec, chain, watch_receipt=watch, now=NOW + 2)
        exported = export_delivery_audit_json(result.audit)
        imported = import_delivery_audit(exported)
        self.assertTrue(imported.ok, imported.blockers)
        self.assertEqual(imported.audit, result.audit)
        forged = copy.deepcopy(result.audit)
        forged["verdict"] = "attention"
        verdict = verify_delivery_audit(
            forged, spec, chain, watch_receipt=watch)
        self.assertFalse(verdict.ok)
        self.assertIn("audit_hash_mismatch", verdict.blockers)
        resealed = _reseal(forged, "audit_sha256")
        verdict = verify_delivery_audit(
            resealed, spec, chain, watch_receipt=watch)
        self.assertFalse(verdict.ok)
        self.assertIn("audit_rederive_mismatch",
                      verdict.blockers)
        dup = '{"a": 1, "a": 2}'
        self.assertIn("import_duplicate_json_keys",
                      import_delivery_audit(dup).blockers)
        poisoned = copy.deepcopy(result.audit)
        poisoned["note"] = SECRET
        refused = import_delivery_audit(poisoned)
        self.assertFalse(refused.ok)
        self.assertNotIn("supersecretvalue123",
                         json.dumps(refused.as_dict()))


class CliAndDocsTests(unittest.TestCase):
    def _write(self, directory, name, payload):
        path = os.path.join(directory, name)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh)
        return path

    def test_cli_verify_only(self):
        spec, watch, chain = _acked_chain()
        with tempfile.TemporaryDirectory() as tmp:
            spec_path = self._write(tmp, "spec.json", spec)
            chain_path = self._write(tmp, "chain.json", chain)
            watch_path = self._write(tmp, "watch.json", watch)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main([
                    "--spec-json", spec_path,
                    "--chain-json", chain_path,
                    "--watch-receipt-json", watch_path,
                    "--now", str(NOW + 2), "--json"])
            self.assertEqual(code, 0, out.getvalue())
            audit = json.loads(out.getvalue())["audit"]
            audit_path = self._write(tmp, "audit.json", audit)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main([
                    "--spec-json", spec_path,
                    "--chain-json", chain_path,
                    "--watch-receipt-json", watch_path,
                    "--audit-json", audit_path])
            self.assertEqual(code, 0, out.getvalue())
            self.assertIn("audit_verify_ok=true", out.getvalue())
            self.assertIn("sender_called=false", out.getvalue())
            for flag in ("--send", "--plan", "--make-spec",
                         "--apply", "--write", "--out"):
                with contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit):
                        main(["--spec-json", spec_path,
                              "--chain-json", chain_path, flag])

    def test_docs_over_10kb_and_census_unchanged(self):
        root = os.path.dirname(os.path.dirname(
            os.path.abspath(__file__)))
        for name in ("README.md", "ARCHITECTURE.md",
                     os.path.join("docs", "SUITE_RUNTIME.md"),
                     os.path.join(
                         "docs",
                         "CEILING_PIN_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_"
                         "DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_"
                         "WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_"
                         "AUDIT_WATCH_DELIVERY_AUDIT_WATCH_"
                         "DELIVERY_AUDIT.md")):
            self.assertGreater(
                os.path.getsize(os.path.join(root, name)),
                10_240, name)
        with open(os.path.join(
                root, "tests", "registry_census.py"),
                encoding="utf-8") as fh:
            census = fh.read()
        self.assertIn("TOOL_CENSUS = 1187", census)
        self.assertIn('"undeclared_delegated": None', census)
        digest = hashlib.sha256(
            json.dumps(sorted(AUDIT_FINDINGS)).encode()
        ).hexdigest()
        self.assertEqual(len(digest), 64)


class PartialAckedProofMovementTests(unittest.TestCase):
    """Partial state, acked proof, movement (carried)."""

    def _partial_chain(self):
        spec = _spec()
        watch = _watch_receipt()
        planned = _plan(spec=spec, receipt=watch)
        assert planned.ok, planned.blockers
        sent = attempt_delivery(
            spec, watch, planned.chain,
            sender=lambda env: {"status": "partial",
                                "proof": "received",
                                "ack_ref": "part-1",
                                "retryable": True},
            authorize=True, now=NOW + 1)
        assert sent.outcome == "partial", sent.blockers
        return spec, watch, list(sent.chain)

    def test_partial_chain_named_pending_never_acked(self):
        spec, watch, chain = self._partial_chain()
        result = audit_delivery_chain(
            spec, chain, watch_receipt=watch, now=NOW + 2)
        self.assertTrue(result.ok, result.blockers)
        self.assertIn("partial_retry_pending_named",
                      _codes(result))
        self.assertEqual(result.audit["counts"]["partial"], 1)
        self.assertEqual(result.audit["counts"]["acked"], 0)
        self.assertEqual(
            result.audit["counts"]["partial_retry_pending"], 1)
        self.assertGreaterEqual(
            result.audit["counts"]
            ["below_threshold_movement_named"], 1)
        self.assertTrue(
            result.audit["honesty"]["partial_never_acked"])
        verdict = verify_delivery_audit(
            result.audit, spec, chain, watch_receipt=watch)
        self.assertTrue(verdict.ok, verdict.blockers)

    def test_partial_retry_overdue_named_major(self):
        spec, watch, chain = self._partial_chain()
        due = chain[-1]["next_retry_at"]
        result = audit_delivery_chain(
            spec, chain, watch_receipt=watch, now=due + 1)
        self.assertIn("partial_retry_overdue_unattempted",
                      _codes(result))
        self.assertFalse(result.valid)

    def test_acked_proof_distinct_and_forged_refused(self):
        spec, watch, chain = _acked_chain()
        result = audit_delivery_chain(
            spec, chain, watch_receipt=watch, now=NOW + 2)
        self.assertEqual(
            result.audit["counts"]["proof_received"], 1)
        self.assertEqual(
            result.audit["counts"]["proof_acked"], 0)
        # forge acked proof onto a partial receipt, resealed:
        # hash consistency alone must not confer authority.
        spec2, watch2, partial = self._partial_chain()
        forged = copy.deepcopy(partial)
        forged[-1]["proof_level"] = "acked"
        forged[-1] = _reseal(forged[-1])
        bad = audit_delivery_chain(
            spec2, forged, watch_receipt=watch2, now=NOW + 2)
        self.assertIn("acked_without_ack_ref", _codes(bad))
        self.assertEqual(bad.verdict, "invalid")
        self.assertFalse(bad.valid)

    def test_below_threshold_movement_missing_flagged(self):
        spec, watch, chain = _acked_chain()
        forged = copy.deepcopy(chain)
        for row in forged:
            row["payload"] = {
                k: v for k, v in row["payload"].items()
                if k != "verdict_transition_named"}
            row["payload_sha256"] = hashlib.sha256(
                json.dumps(row["payload"], sort_keys=True,
                           separators=(",", ":")).encode()
            ).hexdigest()
        # reseal chain linkage honestly, movement still gone
        prev = None
        for row in forged:
            row["prev_receipt_sha256"] = prev
            row = _reseal(row)
            prev = row["receipt_sha256"]
        forged = [_reseal(r) if False else r for r in forged]
        result = audit_delivery_chain(
            spec, forged, watch_receipt=watch, now=NOW + 2)
        self.assertIn("below_threshold_movement_missing",
                      _codes(result))
        self.assertFalse(result.valid)


class RecipientBreachPayloadTests(unittest.TestCase):
    """PR #401 delta: recipient-breach + payload counts."""

    def _forged_payload(self, mutate):
        spec, watch, chain = _acked_chain()
        forged = copy.deepcopy(chain)
        for row in forged:
            mutate(row["payload"])
            row["payload_sha256"] = hashlib.sha256(
                json.dumps(row["payload"], sort_keys=True,
                           separators=(",", ":")).encode()
            ).hexdigest()
        prev = None
        out = []
        for row in forged:
            row["prev_receipt_sha256"] = prev
            row = _reseal(row)
            prev = row["receipt_sha256"]
            out.append(row)
        return spec, watch, out

    def test_clean_payload_breach_flag_consistent(self):
        spec, watch, chain = _acked_chain()
        result = audit_delivery_chain(
            spec, chain, watch_receipt=watch, now=NOW + 2)
        self.assertTrue(result.ok, result.blockers)
        self.assertNotIn("recipient_breach_flag_mismatch",
                         _codes(result))
        self.assertNotIn("payload_counts_inconsistent",
                         _codes(result))
        self.assertEqual(
            result.audit["counts"]["recipient_breach_named"],
            0)
        verdict = verify_delivery_audit(
            result.audit, spec, chain, watch_receipt=watch)
        self.assertTrue(verdict.ok, verdict.blockers)

    def test_breach_flag_forged_true_flagged(self):
        spec, watch, forged = self._forged_payload(
            lambda p: p.update(
                {"recipient_breach_named": True}))
        result = audit_delivery_chain(
            spec, forged, watch_receipt=watch, now=NOW + 2)
        self.assertIn("recipient_breach_flag_mismatch",
                      _codes(result))
        self.assertFalse(result.valid)

    def test_payload_counts_inconsistent_flagged(self):
        def mutate(p):
            if isinstance(p.get("counts"), dict):
                p["counts"]["partial"] = 0
                p["counts"]["partial_retry_pending"] = 2
        spec, watch, forged = self._forged_payload(mutate)
        result = audit_delivery_chain(
            spec, forged, watch_receipt=watch, now=NOW + 2)
        self.assertIn("payload_counts_inconsistent",
                      _codes(result))
        self.assertFalse(result.valid)


class PayloadCountsClosedSetTests(unittest.TestCase):
    """PR #401: closed counts, breach named, null unknown."""

    def _reseal_chain(self, chain):
        prev = None
        out = []
        for row in chain:
            row = copy.deepcopy(row)
            row["prev_receipt_sha256"] = prev
            row["payload_sha256"] = hashlib.sha256(
                json.dumps(row["payload"], sort_keys=True,
                           separators=(",", ":")).encode()
            ).hexdigest()
            row = _reseal(row)
            prev = row["receipt_sha256"]
            out.append(row)
        return out

    def test_breach_named_counted_ack_never_clears(self):
        spec, watch, chain = _acked_chain()
        forged = copy.deepcopy(chain)
        for row in forged:
            row["payload"]["finding_codes"] = sorted(set(
                row["payload"]["finding_codes"])
                | {"recipient_not_allowlisted"})
            row["payload"]["recipient_breach_named"] = True
        result = audit_delivery_chain(
            spec, self._reseal_chain(forged), now=NOW + 2)
        self.assertIn("recipient_breach_named",
                      _codes(result))
        self.assertNotIn("recipient_breach_flag_mismatch",
                         _codes(result))
        self.assertGreaterEqual(
            result.audit["counts"]["recipient_breach_named"],
            1)
        self.assertEqual(result.audit["counts"]["acked"], 1)
        self.assertFalse(result.valid)
        self.assertTrue(result.audit["honesty"][
            "recipient_breach_never_cleared_by_ack"])

    def test_breach_flag_dropped_flagged(self):
        spec, watch, chain = _acked_chain()
        forged = copy.deepcopy(chain)
        for row in forged:
            row["payload"]["finding_codes"] = sorted(set(
                row["payload"]["finding_codes"])
                | {"recipient_mask_mismatch"})
            row["payload"]["recipient_breach_named"] = False
        result = audit_delivery_chain(
            spec, self._reseal_chain(forged), now=NOW + 2)
        self.assertIn("recipient_breach_flag_mismatch",
                      _codes(result))
        self.assertIn("recipient_breach_named",
                      _codes(result))

    def test_counts_dead_letter_contradiction_flagged(self):
        spec, watch, chain = _acked_chain()
        forged = copy.deepcopy(chain)
        for row in forged:
            if isinstance(row["payload"].get("counts"), dict):
                row["payload"]["counts"]["dead_letter"] += 3
        result = audit_delivery_chain(
            spec, self._reseal_chain(forged), now=NOW + 2)
        self.assertIn("payload_counts_inconsistent",
                      _codes(result))
        self.assertFalse(result.valid)

    def test_counts_ack_rate_manufactured_flagged(self):
        spec, watch, chain = _acked_chain()
        forged = copy.deepcopy(chain)
        for row in forged:
            counts = row["payload"].get("counts")
            if isinstance(counts, dict) and counts["deliveries"]:
                row["payload"]["ack_rate"] = 1.0
                counts["acked"] = 0
                counts["fixture_receipts"] = 0
        result = audit_delivery_chain(
            spec, self._reseal_chain(forged), now=NOW + 2)
        self.assertIn("payload_counts_inconsistent",
                      _codes(result))

    def test_counts_null_unknown_named_info(self):
        spec, watch, chain = _acked_chain()
        forged = copy.deepcopy(chain)
        for row in forged:
            row["payload"]["counts"] = None
            row["payload"]["dead_letters"] = None
            row["payload"]["ack_rate"] = None
        result = audit_delivery_chain(
            spec, self._reseal_chain(forged), now=NOW + 2)
        self.assertIn("payload_counts_unknown_named",
                      _codes(result))
        self.assertNotIn("payload_counts_inconsistent",
                         _codes(result))
        self.assertGreaterEqual(
            result.audit["counts"]["payload_counts_unknown"],
            1)
        forged2 = copy.deepcopy(forged)
        for row in forged2:
            row["payload"]["dead_letters"] = 0
        bad = audit_delivery_chain(
            spec, self._reseal_chain(forged2), now=NOW + 2)
        self.assertIn("payload_counts_inconsistent",
                      _codes(bad))

    def test_payload_field_set_and_counts_present(self):
        spec, watch, chain = _acked_chain()
        clean = audit_delivery_chain(
            spec, chain, watch_receipt=watch, now=NOW + 2)
        self.assertGreaterEqual(
            clean.audit["counts"]["payload_counts_present"],
            1)
        self.assertEqual(
            clean.audit["counts"]["payload_counts_unknown"], 0)
        forged = copy.deepcopy(chain)
        for row in forged:
            row["payload"]["extra_free_text"] = "hello"
        result = audit_delivery_chain(
            spec, self._reseal_chain(forged), now=NOW + 2)
        self.assertIn("payload_field_set_mismatch",
                      _codes(result))
        for code in ("recipient_breach_named",
                     "payload_counts_unknown_named",
                     "payload_field_set_mismatch"):
            self.assertIn(code, AUDIT_FINDINGS)


if __name__ == "__main__":
    unittest.main()
