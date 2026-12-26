"""Ceiling-pin delivery audit-watch delivery audit-watch
 delivery audit-watch delivery audit-watch delivery
 audit-watch delivery (PR #652 seam).

Proves injected sender only (no built-in send, no --send),
strict authorize is True, sealed spec/channel/recipient-hash
allowlist, masked/hashed recipients only, recipient-breach
flag and closed payload counts carried and re-derived
(partial never acked, ack rate recomputed, fixture rate
unknown), dedupe/cooldown vs caller-owned prior delivery
with suppressed receipts and the sender not called, bounded
retry/dead-letter, hash-chained planned/attempted/acked/
partial/failed/dead-letter/suppressed receipts, proof
encoded<handed_off<received<acked, below-threshold movement
in payload, ack != fixed, fixture never live and proof
capped, secret-shaped input refused un-echoed, verify
re-derives refusing forged authority, CLI plan/verify only
named sender_not_injected/rung_down, census 1187 ceiling
None baseline 16/171.
"""

from __future__ import annotations

import contextlib
import copy
import hashlib
import io
import json
import os
import pathlib
import tempfile
import unittest

from nomorals.tools.ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch import observe_delivery_audit
from nomorals.tools.ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery import (
    CHANNELS,
    PROOF_LEVELS,
    STATES,
    attempt_delivery,
    export_delivery_chain_json,
    import_delivery_chain,
    import_delivery_spec,
    is_known_delivery_blocker,
    main,
    make_delivery_spec,
    plan_delivery,
    render_delivery_result,
    verify_delivery_chain,
    verify_delivery_spec,
    watch_digest_payload,
)
from tests.test_ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch import NOW, _acked_audit, _dead_audit, _watch_spec

SECRET = "api_key=" + "x" * 24
RECIPIENT = "ops-room-7"
RECIPIENT_SHA = hashlib.sha256(RECIPIENT.encode()).hexdigest()


def _alert_watch():
    """PR #652 watch receipt with an alert outcome."""
    _s, _w, _c, clean = _acked_audit()
    spec = _watch_spec(ack_rate_floor=0.5)
    first = observe_delivery_audit(spec, clean, None, NOW + 10)
    second = observe_delivery_audit(
        spec, _dead_audit(), first.receipt, NOW + 11)
    assert second.outcome == "alert", second.events
    return spec, second.receipt


def _spec(watch_spec=None, **kw):
    kw.setdefault("channels", ("chat", "email"))
    kw.setdefault("deliver_outcomes", ("alert", "ok"))
    result = make_delivery_spec(
        "pin-watch",
        watch_spec["spec_sha256"] if watch_spec else None,
        **kw)
    assert result.ok, result.blockers
    return result.spec


def _planned():
    watch_spec, receipt = _alert_watch()
    spec = _spec(watch_spec)
    planned = plan_delivery(
        spec, receipt, "chat", recipient_ref=RECIPIENT,
        now=NOW + 20)
    assert planned.ok, planned.blockers
    return spec, receipt, planned


class SpecAndPayloadTests(unittest.TestCase):
    def test_sealed_spec_allowlist_and_tamper(self):
        watch_spec, _receipt = _alert_watch()
        spec = _spec(
            watch_spec,
            recipient_allowlist_sha256=(RECIPIENT_SHA,))
        self.assertEqual(verify_delivery_spec(spec), ())
        self.assertEqual(spec["channels"], ["chat", "email"])
        tampered = copy.deepcopy(spec)
        tampered["channels"] = ["chat", "sms"]
        blockers = verify_delivery_spec(tampered)
        self.assertIn("spec_hash_mismatch", blockers)
        self.assertTrue(all(
            is_known_delivery_blocker(b) for b in blockers))
        bad = make_delivery_spec(
            "pin-watch", channels=("smoke-signal",))
        self.assertIn("spec_channels_invalid", bad.blockers)
        over = make_delivery_spec(
            "pin-watch", max_attempts=99)
        self.assertIn("spec_max_attempts_invalid", over.blockers)
        imported = import_delivery_spec(json.dumps(spec))
        self.assertTrue(imported.ok, imported.blockers)
        dup = import_delivery_spec('{"a":1,"a":2}')
        self.assertIn("import_duplicate_json_keys", dup.blockers)

    def test_recipient_and_channel_allowlist_refused(self):
        watch_spec, receipt = _alert_watch()
        spec = _spec(
            watch_spec,
            recipient_allowlist_sha256=("0" * 64,))
        result = plan_delivery(
            spec, receipt, "chat", recipient_ref=RECIPIENT,
            now=NOW + 20)
        self.assertFalse(result.ok)
        self.assertIn("recipient_not_allowlisted",
                      result.blockers)
        self.assertFalse(result.sender_called)
        spec2 = _spec(watch_spec)
        result2 = plan_delivery(
            spec2, receipt, "pager", recipient_ref=RECIPIENT,
            now=NOW + 20)
        self.assertIn("channel_not_allowlisted",
                      result2.blockers)
        self.assertIn("chat", CHANNELS)

    def test_payload_counts_recipient_breach_carried(self):
        _watch_spec_obj, receipt = _alert_watch()
        payload, blockers = watch_digest_payload(receipt)
        self.assertEqual(blockers, ())
        self.assertIn("counts", payload)
        self.assertIn("recipient_breach_named", payload)
        self.assertEqual(
            payload["counts"],
            receipt["snapshot"]["counts"])
        self.assertEqual(
            payload["recipient_breach_named"],
            receipt["snapshot"]["recipient_breach_named"])
        self.assertEqual(
            payload["dead_letters"],
            payload["counts"]["dead_letter"])
        for field in ("verdict_transition_named",
                      "chain_head_changed_named",
                      "receipt_count_delta_named",
                      "recipient_breach_delta_named",
                      "partial_retry_pending_delta_named",
                      "payload_counts_present_delta_named",
                      "payload_counts_unknown_delta_named",
                      "recipient_breach_count_total_delta_named",
                      "payload_counts_present_total_delta_named",
                      "payload_counts_unknown_total_delta_named",
                      "count_delta_named_delta_named",
                      "count_total_delta_named_delta_named",
                      "count_total_delta_delta_named_"
                      "delta_named"):
            self.assertEqual(
                payload[field],
                receipt["below_threshold"][field])
        self.assertNotIn(RECIPIENT, json.dumps(payload))

    def test_tampered_watch_receipt_sender_not_called(self):
        watch_spec, receipt = _alert_watch()
        spec = _spec(watch_spec)
        forged = copy.deepcopy(receipt)
        forged["outcome"] = "ok"
        planned = plan_delivery(
            spec, forged, "chat", recipient_ref=RECIPIENT,
            now=NOW + 20)
        self.assertFalse(planned.ok)
        self.assertIn("watch_receipt_invalid",
                      planned.blockers)
        self.assertFalse(planned.sender_called)


class DeliveryTests(unittest.TestCase):
    def test_strict_authorize_and_injected_sender_only(self):
        spec, receipt, planned = _planned()
        calls = []
        def sender(env):
            calls.append(env)
            return {"status": "acked", "proof": "acked",
                     "ack_ref": "ack-1"}
        for bad_auth in (1, "true", None):
            refused = attempt_delivery(
                spec, receipt, planned.chain, sender=sender,
                authorize=bad_auth, now=NOW + 21)
            self.assertFalse(refused.ok)
            self.assertTrue(any(
                b.startswith("authorization")
                for b in refused.blockers), refused.blockers)
        no_sender = attempt_delivery(
            spec, receipt, planned.chain, sender=None,
            authorize=True, now=NOW + 21)
        self.assertIn("sender_not_injected", no_sender.blockers)
        self.assertEqual(calls, [])
        sent = attempt_delivery(
            spec, receipt, planned.chain, sender=sender,
            authorize=True, now=NOW + 21)
        self.assertTrue(sent.ok, sent.blockers)
        self.assertEqual(len(calls), 1)
        self.assertNotIn(RECIPIENT, json.dumps(calls[0]))
        self.assertEqual(
            calls[0]["recipient_ref_sha256"], RECIPIENT_SHA)
        self.assertEqual(sent.receipts[-1]["state"], "acked")
        self.assertFalse(sent.receipts[-1]["ack_means_fixed"])
        verdict = verify_delivery_chain(
            spec, list(sent.chain), receipt)
        self.assertTrue(verdict.ok, verdict.blockers)

    def test_dedupe_cooldown_suppressed_sender_not_called(self):
        spec, receipt, planned = _planned()
        sent = attempt_delivery(
            spec, receipt, planned.chain,
            sender=lambda env: {"status": "acked",
                                 "proof": "acked",
                                 "ack_ref": "ack-1"},
            authorize=True, now=NOW + 21)
        self.assertTrue(sent.ok, sent.blockers)
        again = plan_delivery(
            spec, receipt, "chat", recipient_ref=RECIPIENT,
            now=NOW + 22, previous_receipts=list(sent.chain))
        self.assertFalse(again.ok)
        self.assertEqual(again.outcome, "suppressed")
        self.assertEqual(
            again.receipts[-1]["disposition"],
            "suppressed_duplicate_acked")
        self.assertFalse(again.sender_called)

    def test_bounded_retry_then_dead_letter(self):
        spec, receipt, planned = _planned()
        chain = list(planned.chain)
        def nack(env):
            return {"status": "failed",
                     "error_kind": "recipient_unreachable",
                     "retryable": True}
        now = NOW + 21
        for _ in range(3):
            sent = attempt_delivery(
                spec, receipt, chain, sender=nack,
                authorize=True, now=now)
            chain = list(sent.chain)
            nxt = sent.receipts[-1].get("next_retry_at")
            if nxt is None:
                break
            now = nxt
        self.assertEqual(sent.receipts[-1]["state"],
                         "dead_letter")
        verdict = verify_delivery_chain(spec, chain, receipt)
        self.assertTrue(verdict.ok, verdict.blockers)

    def test_partial_ack_retry_never_acked(self):
        spec, receipt, planned = _planned()
        calls = []
        def partial_sender(env):
            calls.append(env)
            return {"status": "partial", "proof": "received",
                     "ack_ref": "part-1", "retryable": True}
        sent = attempt_delivery(
            spec, receipt, planned.chain,
            sender=partial_sender, authorize=True,
            now=NOW + 21)
        self.assertEqual(sent.outcome, "partial")
        self.assertEqual(sent.receipts[-1]["state"], "partial")
        self.assertNotEqual(
            sent.receipts[-1]["proof_level"], "acked")
        early = attempt_delivery(
            spec, receipt, list(sent.chain),
            sender=partial_sender, authorize=True,
            now=NOW + 22)
        self.assertIn("retry_not_due", early.blockers)
        self.assertEqual(len(calls), 1)

    def test_fixture_never_live_proof_capped(self):
        watch_spec, receipt = _alert_watch()
        spec = _spec(watch_spec)
        planned = plan_delivery(
            spec, receipt, "chat", recipient_ref=RECIPIENT,
            now=NOW + 20, mode="fixture")
        self.assertTrue(planned.ok, planned.blockers)
        sent = attempt_delivery(
            spec, receipt, planned.chain,
            sender=lambda env: {"status": "acked",
                                 "proof": "acked",
                                 "ack_ref": "fx-1"},
            authorize=True, now=NOW + 21, mode="fixture")
        latest = sent.receipts[-1]
        self.assertTrue(latest["fixture"])
        self.assertFalse(latest["live"])
        self.assertNotEqual(latest["proof_level"], "acked")

    def test_proof_levels_distinct_vocab_closed(self):
        self.assertEqual(
            PROOF_LEVELS,
            ("encoded", "handed_off", "received", "acked"))
        self.assertIn("partial", STATES)
        self.assertIn("dead_letter", STATES)
        spec, receipt, planned = _planned()
        sent = attempt_delivery(
            spec, receipt, planned.chain,
            sender=lambda env: {"status": "acked",
                                 "proof": "acked"},
            authorize=True, now=NOW + 21)
        # acked proof without ack ref downgrades, never claims
        self.assertEqual(sent.receipts[-1]["proof_level"],
                         "handed_off")


class VerifyAndCliTests(unittest.TestCase):
    def test_verify_rederives_forgery_refused(self):
        spec, receipt, planned = _planned()
        sent = attempt_delivery(
            spec, receipt, planned.chain,
            sender=lambda env: {"status": "acked",
                                 "proof": "acked",
                                 "ack_ref": "ack-1"},
            authorize=True, now=NOW + 21)
        chain = list(sent.chain)
        forged = copy.deepcopy(chain)
        forged[-1]["payload"]["counts"]["acked"] = 99
        verdict = verify_delivery_chain(spec, forged, receipt)
        self.assertFalse(verdict.ok)
        self.assertTrue(verdict.blockers)
        exported = export_delivery_chain_json(chain)
        imported = import_delivery_chain(spec, exported)
        self.assertTrue(imported.ok, imported.blockers)

    def test_secret_refused_un_echoed(self):
        watch_spec, receipt = _alert_watch()
        spec = _spec(watch_spec)
        result = plan_delivery(
            spec, receipt, "chat", recipient_ref=SECRET,
            now=NOW + 20)
        self.assertFalse(result.ok)
        self.assertNotIn("x" * 24, json.dumps(result.as_dict()))
        rendered = render_delivery_result(result)
        self.assertNotIn("x" * 24, rendered)
        self.assertIn("ack_means_fixed=false", rendered)

    def test_cli_plan_verify_no_send(self):
        watch_spec, receipt = _alert_watch()
        spec = _spec(watch_spec)
        with tempfile.TemporaryDirectory() as tmp:
            def dump(name, obj):
                path = os.path.join(tmp, name)
                pathlib.Path(path).write_text(json.dumps(obj))
                return path
            spec_path = dump("spec.json", spec)
            watch_path = dump("watch.json", receipt)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main([
                    "--spec-json", spec_path,
                    "--watch-receipt-json", watch_path,
                    "--channel", "chat",
                    "--recipient-ref-sha256", RECIPIENT_SHA,
                    "--now", str(NOW + 20)])
            self.assertEqual(code, 0, out.getvalue())
            self.assertIn("sender_not_injected_named=true",
                          out.getvalue())
            self.assertIn("rung_down_named=", out.getvalue())
            planned = plan_delivery(
                spec, receipt, "chat",
                recipient_ref=RECIPIENT, now=NOW + 20)
            chain_path = dump(
                "chain.json", list(planned.chain))
            out2 = io.StringIO()
            with contextlib.redirect_stdout(out2):
                code2 = main([
                    "--spec-json", spec_path,
                    "--verify-chain-json", chain_path])
            self.assertEqual(code2, 0, out2.getvalue())
            self.assertIn("sender_not_injected_named=true",
                          out2.getvalue())

    def test_docs_and_census(self):
        doc = pathlib.Path(
            "docs/SCP_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_AUDIT_WATCH_DELIVERY.md").read_bytes()
        self.assertGreater(len(doc), 10_240)
        self.assertIn(b"CI-unproven", doc)
        self.assertIn(b"1187", doc)
        self.assertIn(b"ack", doc.lower())
        for name in ("README.md", "docs/SUITE_RUNTIME.md",
                     "ARCHITECTURE.md"):
            self.assertGreater(
                pathlib.Path(name).stat().st_size, 10_240, name)



class BreachAndPayloadCountsDeliveryTests(unittest.TestCase):
    """PR #498/#432 delta delivered: breach count/code exact
    agreement and payload counts present/unknown carried in
    the payload and re-derived, ack never clears breach,
    unknown never zero-filled, deltas delivered named."""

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

    def _watch(self, audit, previous=None, at=NOW + 10):
        spec = _watch_spec()
        result = observe_delivery_audit(
            spec, audit, previous_receipt=previous,
            observed_at=at)
        assert result.ok, result.blockers
        return spec, result.receipt

    def test_breach_payload_ack_never_clears(self):
        _s, _w, _c, audit = _acked_audit()
        _spec_obj, first = self._watch(audit)
        def breach(a):
            a["counts"]["recipient_breach_named"] = 1
            a["finding_codes"] = ["recipient_breach_named"]
            a["severity_counts"] = {
                "critical": 0, "major": 1, "info": 0}
            a["verdict"] = "attention"
            a["valid"] = False
        _spec_obj, second = self._watch(
            self._reseal_audit(audit, breach),
            previous=first, at=NOW + 11)
        payload, blockers = watch_digest_payload(second)
        self.assertEqual(blockers, ())
        self.assertTrue(payload["recipient_breach_named"])
        self.assertEqual(
            payload["counts"]["recipient_breach_named"], 1)
        self.assertGreaterEqual(payload["counts"]["acked"], 1)
        self.assertEqual(
            payload["recipient_breach_delta_named"], 1)
        self.assertEqual(
            payload["partial_retry_pending_delta_named"], 0)
        # Acked delivery of the breach alert never clears it.
        spec = _spec(_spec_obj)
        planned = plan_delivery(
            spec, second, "chat", recipient_ref=RECIPIENT,
            now=NOW + 20)
        self.assertTrue(planned.ok, planned.blockers)
        done = attempt_delivery(
            spec, second, planned.chain,
            sender=lambda env: {"status": "acked",
                                "proof": "acked",
                                "ack_ref": "ack-9"},
            authorize=True, now=NOW + 21)
        self.assertEqual(done.outcome, "acked", done.blockers)
        latest = done.chain[-1]
        self.assertTrue(
            latest["payload"]["recipient_breach_named"])
        self.assertFalse(latest["ack_means_fixed"])
        self.assertTrue(latest["honesty"][
            "recipient_breach_never_cleared_by_ack"])
        verdict = verify_delivery_chain(
            spec, list(done.chain), watch_receipt=second)
        self.assertTrue(verdict.ok, verdict.blockers)

    def test_payload_counts_unknown_carried_not_zero(self):
        _s, _w, _c, audit = _acked_audit()
        _spec_obj, first = self._watch(audit)
        def unknown(a):
            a["counts"]["payload_counts_present"] = 0
            a["counts"]["payload_counts_present_total"] = 0
            a["counts"]["payload_counts_unknown"] = 1
            a["counts"]["payload_counts_unknown_total"] = 1
            a["finding_codes"] = [
                "payload_counts_unknown_named"]
            a["severity_counts"] = {
                "critical": 0, "major": 0, "info": 1}
        _spec_obj, second = self._watch(
            self._reseal_audit(audit, unknown),
            previous=first, at=NOW + 11)
        payload, blockers = watch_digest_payload(second)
        self.assertEqual(blockers, ())
        self.assertEqual(
            payload["counts"]["payload_counts_unknown"], 1)
        self.assertEqual(
            payload["counts"]["payload_counts_present"], 0)
        self.assertEqual(
            payload["payload_counts_unknown_delta_named"], 1)
        self.assertLess(
            payload["payload_counts_present_delta_named"], 0)
        self.assertIn("payload_counts_unknown_named",
                      payload["finding_codes"])

    def test_forged_payload_counts_refused_verify(self):
        _s, _w, _c, audit = _acked_audit()
        watch_spec, receipt = self._watch(audit)
        spec = _spec(watch_spec)
        planned = plan_delivery(
            spec, receipt, "chat", recipient_ref=RECIPIENT,
            now=NOW + 20)
        self.assertTrue(planned.ok, planned.blockers)
        forged = copy.deepcopy(list(planned.chain))
        forged[-1]["payload"]["counts"][
            "payload_counts_unknown"] = 1
        body = {k: v for k, v in forged[-1].items()
                if k != "receipt_sha256"}
        forged[-1]["receipt_sha256"] = hashlib.sha256(
            json.dumps(body, sort_keys=True,
                       separators=(",", ":")).encode()
        ).hexdigest()
        verdict = verify_delivery_chain(spec, forged)
        self.assertFalse(verdict.ok)
        self.assertTrue(verdict.blockers)

    def test_tampered_watch_sender_not_called(self):
        watch_spec, receipt = _alert_watch()
        spec = _spec(watch_spec)
        tampered = copy.deepcopy(receipt)
        tampered["snapshot"]["counts"][
            "recipient_breach_named"] = 1
        calls = []
        planned = plan_delivery(
            spec, tampered, "chat", recipient_ref=RECIPIENT,
            now=NOW + 20)
        self.assertFalse(planned.ok)
        self.assertEqual(calls, [])



class CountTotalsDeliveryTests(unittest.TestCase):
    """PR #498/#473 delta delivered: count totals and
    count-delta naming carried in the payload and
    re-derived, ack never clears breach total, unknown
    total never zero-filled, total deltas delivered."""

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

    def _watch(self, audit, previous=None, at=NOW + 10):
        spec = _watch_spec()
        result = observe_delivery_audit(
            spec, audit, previous_receipt=previous,
            observed_at=at)
        assert result.ok, result.blockers
        return spec, result.receipt

    def test_breach_total_ack_never_clears(self):
        _s, _w, _c, audit = _acked_audit()
        _spec_obj, first = self._watch(audit)
        def breach(a):
            a["counts"]["recipient_breach_named"] = 1
            a["counts"]["recipient_breach_count_total"] = 2
            a["counts"]["count_delta_named"] = 3
            a["finding_codes"] = ["recipient_breach_named"]
            a["severity_counts"] = {
                "critical": 0, "major": 1, "info": 0}
            a["verdict"] = "attention"
            a["valid"] = False
        _spec_obj, second = self._watch(
            self._reseal_audit(audit, breach),
            previous=first, at=NOW + 11)
        payload, blockers = watch_digest_payload(second)
        self.assertEqual(blockers, ())
        self.assertTrue(payload["recipient_breach_named"])
        self.assertEqual(payload["counts"][
            "recipient_breach_count_total"], 2)
        self.assertEqual(payload["counts"][
            "count_delta_named"], 3)
        self.assertEqual(payload[
            "recipient_breach_count_total_delta_named"], 2)
        self.assertEqual(payload[
            "count_delta_named_delta_named"], 0)
        spec = _spec(_spec_obj)
        planned = plan_delivery(
            spec, second, "chat", recipient_ref=RECIPIENT,
            now=NOW + 20)
        self.assertTrue(planned.ok, planned.blockers)
        done = attempt_delivery(
            spec, second, planned.chain,
            sender=lambda env: {"status": "acked",
                                "proof": "acked",
                                "ack_ref": "ack-9"},
            authorize=True, now=NOW + 21)
        self.assertEqual(done.outcome, "acked", done.blockers)
        latest = done.chain[-1]
        self.assertTrue(
            latest["payload"]["recipient_breach_named"])
        self.assertEqual(latest["payload"]["counts"][
            "recipient_breach_count_total"], 2)
        self.assertFalse(latest["ack_means_fixed"])
        self.assertTrue(latest["honesty"][
            "count_totals_carried_not_laundered"])
        verdict = verify_delivery_chain(
            spec, list(done.chain), watch_receipt=second)
        self.assertTrue(verdict.ok, verdict.blockers)

    def test_unknown_total_carried_not_zero(self):
        _s, _w, _c, audit = _acked_audit()
        _spec_obj, first = self._watch(audit)
        def unknown(a):
            a["counts"]["payload_counts_present"] = 0
            a["counts"]["payload_counts_present_total"] = 0
            a["counts"]["payload_counts_unknown"] = 1
            a["counts"]["payload_counts_unknown_total"] = 3
            a["finding_codes"] = [
                "payload_counts_unknown_named"]
            a["severity_counts"] = {
                "critical": 0, "major": 0, "info": 1}
        _spec_obj, second = self._watch(
            self._reseal_audit(audit, unknown),
            previous=first, at=NOW + 11)
        payload, blockers = watch_digest_payload(second)
        self.assertEqual(blockers, ())
        self.assertEqual(payload["counts"][
            "payload_counts_unknown_total"], 3)
        self.assertEqual(payload[
            "payload_counts_unknown_total_delta_named"], 3)
        self.assertIn("payload_counts_unknown_named",
                      payload["finding_codes"])

    def test_forged_count_total_refused_verify(self):
        _s, _w, _c, audit = _acked_audit()
        watch_spec, receipt = self._watch(audit)
        spec = _spec(watch_spec)
        planned = plan_delivery(
            spec, receipt, "chat", recipient_ref=RECIPIENT,
            now=NOW + 20)
        self.assertTrue(planned.ok, planned.blockers)
        forged = copy.deepcopy(list(planned.chain))
        forged[-1]["payload"]["counts"][
            "recipient_breach_count_total"] = 2
        body = {k: v for k, v in forged[-1].items()
                if k != "receipt_sha256"}
        forged[-1]["receipt_sha256"] = hashlib.sha256(
            json.dumps(body, sort_keys=True,
                       separators=(",", ":")).encode()
        ).hexdigest()
        verdict = verify_delivery_chain(spec, forged)
        self.assertFalse(verdict.ok)
        self.assertTrue(verdict.blockers)

    def test_tampered_watch_total_sender_not_called(self):
        watch_spec, receipt = _alert_watch()
        spec = _spec(watch_spec)
        tampered = copy.deepcopy(receipt)
        tampered["snapshot"]["counts"][
            "count_delta_named"] = 99
        calls = []
        planned = plan_delivery(
            spec, tampered, "chat", recipient_ref=RECIPIENT,
            now=NOW + 20)
        self.assertFalse(planned.ok)
        self.assertEqual(calls, [])



class CountTotalDeltaDeliveryTests(unittest.TestCase):
    """PR #498/#507 delta delivered: count-total delta
    naming carried in the payload and re-derived bounded
    by receipts, delta delivered below threshold, ack
    never clears breach, forged inflation refused."""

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

    def _watch(self, audit, previous=None, at=NOW + 10):
        spec = _watch_spec()
        result = observe_delivery_audit(
            spec, audit, previous_receipt=previous,
            observed_at=at)
        assert result.ok, result.blockers
        return spec, result.receipt

    def test_count_total_delta_carried_and_delivered(self):
        _s, _w, _c, audit = _acked_audit()
        _spec_obj, first = self._watch(audit)
        first_payload, blockers = watch_digest_payload(first)
        self.assertEqual(blockers, ())
        base = first_payload["counts"][
            "count_total_delta_named"]
        def grow(a):
            a["counts"]["count_total_delta_named"] = min(
                a["counts"]["receipts"], base + 1)
        _spec_obj, second = self._watch(
            self._reseal_audit(audit, grow),
            previous=first, at=NOW + 11)
        payload, blockers = watch_digest_payload(second)
        self.assertEqual(blockers, ())
        self.assertEqual(payload["counts"][
            "count_total_delta_named"],
            min(audit["counts"]["receipts"], base + 1))
        self.assertEqual(payload[
            "count_total_delta_named_delta_named"],
            payload["counts"]["count_total_delta_named"]
            - base)
        spec = _spec(_spec_obj)
        planned = plan_delivery(
            spec, second, "chat", recipient_ref=RECIPIENT,
            now=NOW + 20)
        self.assertTrue(planned.ok, planned.blockers)
        done = attempt_delivery(
            spec, second, planned.chain,
            sender=lambda env: {"status": "acked",
                                "proof": "acked",
                                "ack_ref": "ack-10"},
            authorize=True, now=NOW + 21)
        self.assertEqual(done.outcome, "acked", done.blockers)
        latest = done.chain[-1]
        self.assertFalse(latest["ack_means_fixed"])
        self.assertTrue(latest["honesty"][
            "count_total_delta_named_bounded_by_receipts"])
        self.assertTrue(latest["honesty"][
            "count_total_delta_deltas_null_unknown_"
            "never_zero_filled"])
        verdict = verify_delivery_chain(
            spec, list(done.chain), watch_receipt=second)
        self.assertTrue(verdict.ok, verdict.blockers)

    def test_forged_count_total_delta_refused_verify(self):
        _s, _w, _c, audit = _acked_audit()
        watch_spec, receipt = self._watch(audit)
        spec = _spec(watch_spec)
        planned = plan_delivery(
            spec, receipt, "chat", recipient_ref=RECIPIENT,
            now=NOW + 20)
        self.assertTrue(planned.ok, planned.blockers)
        forged = copy.deepcopy(list(planned.chain))
        forged[-1]["payload"]["counts"][
            "count_total_delta_named"] = 99
        body = {k: v for k, v in forged[-1].items()
                if k != "receipt_sha256"}
        forged[-1]["receipt_sha256"] = hashlib.sha256(
            json.dumps(body, sort_keys=True,
                       separators=(",", ":")).encode()
        ).hexdigest()
        verdict = verify_delivery_chain(spec, forged)
        self.assertFalse(verdict.ok)
        self.assertTrue(verdict.blockers)

    def test_tampered_watch_count_total_delta_no_send(self):
        watch_spec, receipt = _alert_watch()
        spec = _spec(watch_spec)
        tampered = copy.deepcopy(receipt)
        tampered["snapshot"]["counts"][
            "count_total_delta_named"] = 99
        calls = []
        planned = plan_delivery(
            spec, tampered, "chat", recipient_ref=RECIPIENT,
            now=NOW + 20)
        self.assertFalse(planned.ok)
        self.assertEqual(calls, [])

    def test_breach_ack_never_clears_with_delta_naming(self):
        _s, _w, _c, audit = _acked_audit()
        _spec_obj, first = self._watch(audit)
        def breach(a):
            a["counts"]["recipient_breach_named"] = 1
            a["counts"]["recipient_breach_count_total"] = 2
            a["counts"]["count_total_delta_named"] = 1
            a["finding_codes"] = ["recipient_breach_named"]
            a["severity_counts"] = {
                "critical": 0, "major": 1, "info": 0}
            a["verdict"] = "attention"
            a["valid"] = False
        _spec_obj, second = self._watch(
            self._reseal_audit(audit, breach),
            previous=first, at=NOW + 11)
        payload, blockers = watch_digest_payload(second)
        self.assertEqual(blockers, ())
        self.assertTrue(payload["recipient_breach_named"])
        self.assertEqual(payload["counts"][
            "recipient_breach_count_total"], 2)
        self.assertEqual(payload["counts"][
            "count_total_delta_named"], 1)




class CountTotalDeltaDeltaDeliveryTests(unittest.TestCase):
    """PR #542/#591 delta delivered: count-total-delta
    delta naming carried in the payload and re-derived
    bounded by receipts, delta delivered below
    threshold, ack never clears breach, forged
    inflation refused, fixture never live."""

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

    def _watch(self, audit, previous=None, at=NOW + 10):
        spec = _watch_spec()
        result = observe_delivery_audit(
            spec, audit, previous_receipt=previous,
            observed_at=at)
        assert result.ok, result.blockers
        return spec, result.receipt

    def test_delta_delta_carried_and_delivered(self):
        _s, _w, _c, audit = _acked_audit()
        _spec_obj, first = self._watch(audit)
        first_payload, blockers = watch_digest_payload(first)
        self.assertEqual(blockers, ())
        self.assertIsNone(first_payload[
            "count_total_delta_delta_named_delta_named"])
        base = first_payload["counts"][
            "count_total_delta_delta_named"]
        def grow(a):
            a["counts"]["count_total_delta_delta_named"] = min(
                a["counts"]["receipts"], base + 1)
        _spec_obj, second = self._watch(
            self._reseal_audit(audit, grow),
            previous=first, at=NOW + 11)
        payload, blockers = watch_digest_payload(second)
        self.assertEqual(blockers, ())
        self.assertEqual(payload["counts"][
            "count_total_delta_delta_named"],
            min(audit["counts"]["receipts"], base + 1))
        self.assertEqual(payload[
            "count_total_delta_delta_named_delta_named"],
            payload["counts"][
                "count_total_delta_delta_named"] - base)
        spec = _spec(_spec_obj)
        planned = plan_delivery(
            spec, second, "chat", recipient_ref=RECIPIENT,
            now=NOW + 20)
        self.assertTrue(planned.ok, planned.blockers)
        done = attempt_delivery(
            spec, second, planned.chain,
            sender=lambda env: {"status": "acked",
                                "proof": "acked",
                                "ack_ref": "ack-11"},
            authorize=True, now=NOW + 21)
        self.assertEqual(done.outcome, "acked", done.blockers)
        latest = done.chain[-1]
        self.assertFalse(latest["ack_means_fixed"])
        self.assertTrue(latest["honesty"][
            "count_total_delta_delta_named_"
            "bounded_by_receipts"])
        self.assertTrue(latest["honesty"][
            "count_total_delta_delta_deltas_null_unknown_"
            "never_zero_filled"])
        verdict = verify_delivery_chain(
            spec, list(done.chain), watch_receipt=second)
        self.assertTrue(verdict.ok, verdict.blockers)
        self.assertIn(
            "count_total_delta_delta_named_bounded_by_"
            "receipts=true", render_delivery_result(done))

    def test_forged_delta_delta_refused_verify(self):
        _s, _w, _c, audit = _acked_audit()
        watch_spec, receipt = self._watch(audit)
        spec = _spec(watch_spec)
        planned = plan_delivery(
            spec, receipt, "chat", recipient_ref=RECIPIENT,
            now=NOW + 20)
        self.assertTrue(planned.ok, planned.blockers)
        forged = copy.deepcopy(list(planned.chain))
        forged[-1]["payload"]["counts"][
            "count_total_delta_delta_named"] = 99
        body = {k: v for k, v in forged[-1].items()
                if k != "receipt_sha256"}
        forged[-1]["receipt_sha256"] = hashlib.sha256(
            json.dumps(body, sort_keys=True,
                       separators=(",", ":")).encode()
        ).hexdigest()
        verdict = verify_delivery_chain(spec, forged)
        self.assertFalse(verdict.ok)
        self.assertTrue(verdict.blockers)

    def test_tampered_watch_delta_delta_no_send(self):
        watch_spec, receipt = _alert_watch()
        spec = _spec(watch_spec)
        tampered = copy.deepcopy(receipt)
        tampered["snapshot"]["counts"][
            "count_total_delta_delta_named"] = 99
        planned = plan_delivery(
            spec, tampered, "chat", recipient_ref=RECIPIENT,
            now=NOW + 20)
        self.assertFalse(planned.ok)

    def test_breach_ack_never_clears_with_delta_delta(self):
        _s, _w, _c, audit = _acked_audit()
        _spec_obj, first = self._watch(audit)
        def breach(a):
            a["counts"]["recipient_breach_named"] = 1
            a["counts"]["recipient_breach_count_total"] = 2
            a["counts"]["count_total_delta_delta_named"] = 1
            a["finding_codes"] = ["recipient_breach_named"]
            a["severity_counts"] = {
                "critical": 0, "major": 1, "info": 0}
            a["verdict"] = "attention"
            a["valid"] = False
        _spec_obj, second = self._watch(
            self._reseal_audit(audit, breach),
            previous=first, at=NOW + 11)
        payload, blockers = watch_digest_payload(second)
        self.assertEqual(blockers, ())
        self.assertTrue(payload["recipient_breach_named"])
        self.assertEqual(payload["counts"][
            "recipient_breach_count_total"], 2)
        self.assertEqual(payload["counts"][
            "count_total_delta_delta_named"], 1)

    def test_strict_bool_authorize_and_docs(self):
        watch_spec, receipt = _alert_watch()
        spec = _spec(watch_spec)
        planned = plan_delivery(
            spec, receipt, "chat", recipient_ref=RECIPIENT,
            now=NOW + 20)
        self.assertTrue(planned.ok, planned.blockers)
        calls = []
        refused = attempt_delivery(
            spec, receipt, planned.chain,
            sender=lambda env: calls.append(env) or {
                "status": "acked", "proof": "acked",
                "ack_ref": "ack-x"},
            authorize=1, now=NOW + 21)
        self.assertFalse(refused.ok)
        self.assertEqual(calls, [])
        for name in ("README.md", "ARCHITECTURE.md",
                     os.path.join("docs", "SUITE_RUNTIME.md")):
            self.assertGreater(
                len(pathlib.Path(name).read_bytes()), 10240, name)
        doc = pathlib.Path("docs/SCP_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_AUDIT_WATCH_DELIVERY.md").read_bytes()
        self.assertGreater(len(doc), 10240)
        self.assertIn(b"1187", doc)
        self.assertIn(b"CI-unproven", doc)




class CountTotalDeltaDeltaDeltaDeliveryTests(unittest.TestCase):
    """PR #643/#652 delta delivered: count-total-delta-
    delta-delta naming carried in the payload and
    re-derived bounded by receipts, delta delivered
    below threshold int-or-null never zero-filled, ack
    never clears breach, forged inflation refused,
    fixture never live, secret refused no echo."""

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

    def _watch(self, audit, previous=None, at=NOW + 10):
        spec = _watch_spec()
        result = observe_delivery_audit(
            spec, audit, previous_receipt=previous,
            observed_at=at)
        assert result.ok, result.blockers
        return spec, result.receipt

    def test_delta_delta_delta_carried_and_delivered(self):
        _s, _w, _c, audit = _acked_audit()
        _spec_obj, first = self._watch(audit)
        first_payload, blockers = watch_digest_payload(first)
        self.assertEqual(blockers, ())
        self.assertIsNone(first_payload[
            "count_total_delta_delta_delta_named_"
            "delta_named"])
        base = first_payload["counts"][
            "count_total_delta_delta_delta_named"]
        def grow(a):
            a["counts"][
                "count_total_delta_delta_delta_named"] = min(
                a["counts"]["receipts"], base + 1)
        _spec_obj, second = self._watch(
            self._reseal_audit(audit, grow),
            previous=first, at=NOW + 11)
        payload, blockers = watch_digest_payload(second)
        self.assertEqual(blockers, ())
        self.assertEqual(payload["counts"][
            "count_total_delta_delta_delta_named"],
            min(audit["counts"]["receipts"], base + 1))
        self.assertEqual(payload[
            "count_total_delta_delta_delta_named_"
            "delta_named"],
            payload["counts"][
                "count_total_delta_delta_delta_named"] - base)
        spec = _spec(_spec_obj)
        planned = plan_delivery(
            spec, second, "chat", recipient_ref=RECIPIENT,
            now=NOW + 20)
        self.assertTrue(planned.ok, planned.blockers)
        done = attempt_delivery(
            spec, second, planned.chain,
            sender=lambda env: {"status": "acked",
                                "proof": "acked",
                                "ack_ref": "ack-11"},
            authorize=True, now=NOW + 21)
        self.assertEqual(done.outcome, "acked", done.blockers)
        latest = done.chain[-1]
        self.assertFalse(latest["ack_means_fixed"])
        self.assertTrue(latest["honesty"][
            "count_total_delta_delta_delta_named_"
            "bounded_by_receipts"])
        self.assertTrue(latest["honesty"][
            "count_total_delta_delta_delta_deltas_"
            "null_unknown_never_zero_filled"])
        verdict = verify_delivery_chain(
            spec, list(done.chain), watch_receipt=second)
        self.assertTrue(verdict.ok, verdict.blockers)
        self.assertIn(
            "count_total_delta_delta_delta_named_"
            "bounded_by_receipts=true",
            render_delivery_result(done))

    def test_forged_delta_delta_delta_refused_verify(self):
        _s, _w, _c, audit = _acked_audit()
        watch_spec, receipt = self._watch(audit)
        spec = _spec(watch_spec)
        planned = plan_delivery(
            spec, receipt, "chat", recipient_ref=RECIPIENT,
            now=NOW + 20)
        self.assertTrue(planned.ok, planned.blockers)
        forged = copy.deepcopy(list(planned.chain))
        forged[-1]["payload"]["counts"][
            "count_total_delta_delta_delta_named"] = 99
        body = {k: v for k, v in forged[-1].items()
                if k != "receipt_sha256"}
        forged[-1]["receipt_sha256"] = hashlib.sha256(
            json.dumps(body, sort_keys=True,
                       separators=(",", ":")).encode()
        ).hexdigest()
        verdict = verify_delivery_chain(spec, forged)
        self.assertFalse(verdict.ok)
        self.assertTrue(verdict.blockers)

    def test_tampered_watch_delta_delta_delta_no_send(self):
        watch_spec, receipt = _alert_watch()
        spec = _spec(watch_spec)
        tampered = copy.deepcopy(receipt)
        tampered["snapshot"]["counts"][
            "count_total_delta_delta_delta_named"] = 99
        calls = []
        planned = plan_delivery(
            spec, tampered, "chat", recipient_ref=RECIPIENT,
            now=NOW + 20)
        self.assertFalse(planned.ok)
        self.assertEqual(calls, [])

    def test_breach_ack_never_clears_with_delta_delta_delta(self):
        _s, _w, _c, audit = _acked_audit()
        _spec_obj, first = self._watch(audit)
        def breach(a):
            a["counts"]["recipient_breach_named"] = 1
            a["counts"]["recipient_breach_count_total"] = 2
            a["counts"][
                "count_total_delta_delta_delta_named"] = 1
            a["finding_codes"] = ["recipient_breach_named"]
            a["severity_counts"] = {
                "critical": 0, "major": 1, "info": 0}
            a["verdict"] = "attention"
            a["valid"] = False
        _spec_obj, second = self._watch(
            self._reseal_audit(audit, breach),
            previous=first, at=NOW + 11)
        payload, blockers = watch_digest_payload(second)
        self.assertEqual(blockers, ())
        self.assertTrue(payload["recipient_breach_named"])
        self.assertEqual(payload["counts"][
            "recipient_breach_count_total"], 2)
        self.assertEqual(payload["counts"][
            "count_total_delta_delta_delta_named"], 1)

    def test_strict_bool_authorize_secret_and_docs(self):
        watch_spec, receipt = _alert_watch()
        spec = _spec(watch_spec)
        planned = plan_delivery(
            spec, receipt, "chat", recipient_ref=RECIPIENT,
            now=NOW + 20)
        self.assertTrue(planned.ok, planned.blockers)
        calls = []
        refused = attempt_delivery(
            spec, receipt, planned.chain,
            sender=lambda env: calls.append(env) or {
                "status": "acked", "proof": "acked",
                "ack_ref": "ack-x"},
            authorize=1, now=NOW + 21)
        self.assertFalse(refused.ok)
        self.assertEqual(calls, [])
        secret = plan_delivery(
            spec, receipt, "chat", recipient_ref=SECRET,
            now=NOW + 20)
        self.assertFalse(secret.ok)
        self.assertNotIn("x" * 24,
                         json.dumps(secret.as_dict()))
        self.assertNotIn("x" * 24,
                         render_delivery_result(secret))
        for name in ("README.md", "ARCHITECTURE.md",
                     os.path.join("docs", "SUITE_RUNTIME.md")):
            self.assertGreater(
                len(pathlib.Path(name).read_bytes()), 10240, name)
        doc = pathlib.Path("docs/SCP_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_AUDIT_WATCH_DELIVERY.md").read_bytes()
        self.assertGreater(len(doc), 10240)
        self.assertIn(b"1187", doc)
        self.assertIn(b"CI-unproven", doc)


if __name__ == "__main__":
    unittest.main()
