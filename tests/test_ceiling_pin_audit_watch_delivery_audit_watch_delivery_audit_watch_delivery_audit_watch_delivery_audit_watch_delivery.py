"""Ceiling-pin delivery audit watch delivery (PR #286 seam).

Proves injected sender only (no built-in send, no --send),
strict authorize is True, sealed spec/channel/recipient-hash
allowlist, masked/hashed recipients only, dedupe/cooldown vs
caller-owned prior delivery with suppressed receipts and the
sender not called, bounded retry/dead-letter, hash-chained
planned/attempted/acked/failed/dead-letter/suppressed
receipts, proof encoded<handed_off<received<acked, partial
ack state, below-threshold movement in payload, ack != fixed,
fixture never live and proof capped, secret-shaped input
refused un-echoed, verify re-derives, CLI plan/verify only,
census 1187 ceiling None baseline 16/171.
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

from nomorals.tools.ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch import (
    observe_delivery_audit,
)
from nomorals.tools.ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery import (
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
from tests.test_ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch import (
    NOW,
    _acked_audit,
    _dead_audit,
    _watch_spec,
)

SECRET = "token=" + "supersecretvalue123"
RECIPIENT = "ops-room-7"
RECIPIENT_SHA = hashlib.sha256(RECIPIENT.encode()).hexdigest()


def _alert_watch():
    """PR #286 watch receipt with an alert outcome."""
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


def _plan(spec=None, receipt=None, **kw):
    if receipt is None:
        watch_spec, receipt = _alert_watch()
        spec = spec or _spec(watch_spec)
    if spec is None:
        result = make_delivery_spec(
            receipt["watch_id"], receipt["spec_sha256"],
            channels=("chat", "email"),
            deliver_outcomes=("alert", "ok"))
        assert result.ok, result.blockers
        spec = result.spec
    kw.setdefault("channel", "chat")
    kw.setdefault("recipient_ref", RECIPIENT)
    kw.setdefault("now", NOW + 100)
    return plan_delivery(spec, receipt, **kw)


class SpecTests(unittest.TestCase):
    def test_sealed_spec_allowlist_and_tamper(self):
        watch_spec, _receipt = _alert_watch()
        spec = _spec(
            watch_spec,
            recipient_allowlist_sha256=(RECIPIENT_SHA,))
        self.assertEqual(verify_delivery_spec(spec), ())
        self.assertEqual(spec["channels"], ["chat", "email"])
        self.assertEqual(
            spec["recipient_allowlist_sha256"], [RECIPIENT_SHA])
        tampered = copy.deepcopy(spec)
        tampered["channels"] = ["chat", "sms"]
        blockers = verify_delivery_spec(tampered)
        self.assertIn("spec_hash_mismatch", blockers)
        self.assertTrue(all(
            is_known_delivery_blocker(b) for b in blockers))
        bad = make_delivery_spec(
            "pin-watch", channels=("smoke-signal",))
        self.assertIn("spec_channels_invalid", bad.blockers)
        bad = make_delivery_spec(
            "pin-watch", recipient_allowlist_sha256=("nope",))
        self.assertIn(
            "spec_recipient_allowlist_invalid", bad.blockers)
        imported = import_delivery_spec(json.dumps(spec))
        self.assertTrue(imported.ok, imported.blockers)
        dup = import_delivery_spec('{"a":1,"a":2}')
        self.assertIn("import_duplicate_json_keys", dup.blockers)

    def test_recipient_not_allowlisted_refused(self):
        watch_spec, receipt = _alert_watch()
        spec = _spec(
            watch_spec,
            recipient_allowlist_sha256=("0" * 64,))
        result = _plan(spec, receipt)
        self.assertFalse(result.ok)
        self.assertIn("recipient_not_allowlisted",
                      result.blockers)
        self.assertFalse(result.sender_called)


class PayloadTests(unittest.TestCase):
    def test_payload_closed_vocab_masked_hashed_only(self):
        _watch_spec_r, receipt = _alert_watch()
        payload, blockers = watch_digest_payload(receipt)
        self.assertEqual(blockers, ())
        self.assertEqual(payload["outcome"], "alert")
        self.assertIn("dead_letter_growth",
                      [e["event"] for e in payload["events"]])
        self.assertGreater(payload["dead_letters"], 0)
        self.assertFalse(payload["ack_claimed_fixed_named"])
        planned = _plan(receipt=receipt)
        self.assertTrue(planned.ok, planned.blockers)
        row = planned.receipts[-1]
        self.assertEqual(row["recipient_ref_sha256"],
                         RECIPIENT_SHA)
        self.assertTrue(
            row["recipient_masked"].startswith("sha256:"))
        self.assertNotIn(RECIPIENT, json.dumps(planned.as_dict()))
        self.assertEqual(row["proof_level"], "encoded")
        self.assertFalse(row["ack_means_fixed"])

    def test_tampered_watch_receipt_refused(self):
        _ws, receipt = _alert_watch()
        forged = copy.deepcopy(receipt)
        forged["outcome"] = "ok"
        payload, blockers = watch_digest_payload(forged)
        self.assertIsNone(payload)
        self.assertIn("watch_receipt_invalid", blockers)


class DeliveryTests(unittest.TestCase):
    def test_strict_authorize_and_injected_sender_only(self):
        watch_spec, receipt = _alert_watch()
        spec = _spec(watch_spec)
        planned = _plan(spec, receipt)
        calls = []

        def sender(envelope):
            calls.append(envelope)
            return {"status": "acked", "proof": "received",
                    "ack_ref": "ack-9"}

        for bad in (1, "true", None, False):
            refused = attempt_delivery(
                spec, receipt, planned.chain, sender=sender,
                authorize=bad, now=NOW + 101)
            self.assertFalse(refused.ok)
            self.assertFalse(refused.sender_called)
        self.assertEqual(calls, [])
        missing = attempt_delivery(
            spec, receipt, planned.chain, sender=None,
            authorize=True, now=NOW + 101)
        self.assertIn("sender_not_injected", missing.blockers)
        done = attempt_delivery(
            spec, receipt, planned.chain, sender=sender,
            authorize=True, now=NOW + 101)
        self.assertEqual(done.outcome, "acked")
        self.assertEqual(
            [r["state"] for r in done.chain],
            ["planned", "attempted", "acked"])
        self.assertEqual(done.chain[-1]["proof_level"],
                         "received")
        self.assertFalse(done.chain[-1]["ack_means_fixed"])
        self.assertEqual(
            done.chain[-1]["underlying_outcome"], "alert")
        self.assertNotIn(RECIPIENT, json.dumps(calls))
        verdict = verify_delivery_chain(
            spec, list(done.chain), receipt)
        self.assertTrue(verdict.ok, verdict.blockers)

    def test_dedupe_cooldown_suppressed_sender_not_called(self):
        watch_spec, receipt = _alert_watch()
        spec = _spec(watch_spec, cooldown_seconds=3600)
        planned = _plan(spec, receipt)
        done = attempt_delivery(
            spec, receipt, planned.chain,
            sender=lambda env: {"status": "acked",
                                "proof": "handed_off"},
            authorize=True, now=NOW + 101)
        self.assertEqual(done.outcome, "acked")
        calls = []
        again = _plan(spec, receipt, now=NOW + 200,
                      previous_receipts=done.chain)
        self.assertEqual(again.outcome, "suppressed")
        self.assertEqual(
            again.receipts[-1]["disposition"],
            "suppressed_duplicate_acked")
        attempted = attempt_delivery(
            spec, receipt, again.chain,
            sender=lambda env: calls.append(env) or {
                "status": "acked"},
            authorize=True, now=NOW + 201)
        self.assertFalse(attempted.sender_called)
        self.assertEqual(calls, [])
        # Cooldown: a fresh planned key repeated inside the
        # window suppresses before any ack exists.
        first = _plan(spec, receipt, now=NOW + 100)
        repeat = _plan(spec, receipt, now=NOW + 200,
                       previous_receipts=first.chain)
        self.assertEqual(repeat.outcome, "suppressed")
        self.assertEqual(
            repeat.receipts[-1]["disposition"],
            "suppressed_cooldown")
        verdict = verify_delivery_chain(
            spec, list(repeat.chain), receipt)
        self.assertTrue(verdict.ok, verdict.blockers)

    def test_bounded_retry_then_dead_letter(self):
        watch_spec, receipt = _alert_watch()
        spec = _spec(watch_spec, max_attempts=2,
                     backoff_seconds=(60, 300))
        planned = _plan(spec, receipt)
        failed = attempt_delivery(
            spec, receipt, planned.chain,
            sender=lambda env: {
                "status": "failed",
                "error_kind": "recipient_unreachable",
                "retryable": True},
            authorize=True, now=NOW + 101)
        self.assertEqual(failed.outcome, "failed")
        self.assertEqual(failed.chain[-1]["next_retry_at"],
                         NOW + 161)
        early = attempt_delivery(
            spec, receipt, failed.chain,
            sender=lambda env: {"status": "acked"},
            authorize=True, now=NOW + 120)
        self.assertIn("retry_not_due", early.blockers)
        self.assertFalse(early.sender_called)
        dead = attempt_delivery(
            spec, receipt, failed.chain,
            sender=lambda env: {
                "status": "failed",
                "error_kind": "recipient_unreachable",
                "retryable": True},
            authorize=True, now=NOW + 161)
        self.assertEqual(dead.outcome, "dead_letter")
        self.assertEqual(
            dead.chain[-1]["disposition"],
            "dead_letter_exhausted")
        verdict = verify_delivery_chain(
            spec, list(dead.chain), receipt)
        self.assertTrue(verdict.ok, verdict.blockers)
        self.assertEqual(
            verdict.states,
            ("planned", "attempted", "failed", "attempted",
             "dead_letter"))

    def test_non_retryable_dead_letter_and_sender_exception(self):
        watch_spec, receipt = _alert_watch()
        spec = _spec(watch_spec)
        planned = _plan(spec, receipt)

        def boom(envelope):
            raise RuntimeError("nope")

        failed = attempt_delivery(
            spec, receipt, planned.chain, sender=boom,
            authorize=True, now=NOW + 101)
        self.assertEqual(failed.outcome, "failed")
        self.assertEqual(failed.chain[-1]["error_kind"],
                         "sender_exception")
        planned2 = _plan(spec, receipt, channel="email")
        dead = attempt_delivery(
            spec, receipt, planned2.chain,
            sender=lambda env: {
                "status": "failed",
                "error_kind": "sender_rejected",
                "retryable": False},
            authorize=True, now=NOW + 101)
        self.assertEqual(dead.outcome, "dead_letter")
        self.assertEqual(
            dead.chain[-1]["disposition"],
            "dead_letter_non_retryable")

    def test_fixture_never_live_proof_capped(self):
        watch_spec, receipt = _alert_watch()
        spec = _spec(watch_spec)
        planned = _plan(spec, receipt, mode="fixture")
        done = attempt_delivery(
            spec, receipt, planned.chain,
            sender=lambda env: {"status": "acked",
                                "proof": "received",
                                "ack_ref": "ack-fx"},
            authorize=True, now=NOW + 101)
        self.assertEqual(done.outcome, "acked")
        self.assertTrue(done.chain[-1]["fixture"])
        self.assertFalse(done.chain[-1]["live"])
        self.assertEqual(done.chain[-1]["proof_level"],
                         "handed_off")
        self.assertEqual(
            done.chain[-1]["disposition"],
            "fixture_acked_never_live")
        # A fixture ack never suppresses the live delivery.
        live = _plan(spec, receipt, now=NOW + 5000,
                     previous_receipts=done.chain)
        self.assertEqual(live.outcome, "planned")

    def test_proof_order_and_vocab_closed(self):
        self.assertEqual(
            PROOF_LEVELS,
            ("encoded", "handed_off", "received", "acked"))
        self.assertEqual(
            STATES,
            ("planned", "attempted", "acked", "partial",
             "failed", "dead_letter", "suppressed"))
        self.assertEqual(
            CHANNELS,
            ("chat", "email", "webhook", "sms", "pager"))

    def test_verify_rederives_forgery_refused(self):
        watch_spec, receipt = _alert_watch()
        spec = _spec(watch_spec)
        planned = _plan(spec, receipt)
        done = attempt_delivery(
            spec, receipt, planned.chain,
            sender=lambda env: {"status": "acked",
                                "proof": "handed_off"},
            authorize=True, now=NOW + 101)
        forged = copy.deepcopy(list(done.chain))
        forged[-1]["proof_level"] = "received"
        verdict = verify_delivery_chain(spec, forged, receipt)
        self.assertFalse(verdict.ok)
        exported = export_delivery_chain_json(done.chain)
        imported = import_delivery_chain(spec, exported)
        self.assertTrue(imported.ok, imported.blockers)
        text = render_delivery_result(done)
        self.assertIn("ack_means_fixed=false", text)
        self.assertIn("sender_called=true", text)
        self.assertNotIn(RECIPIENT, text)

    def test_secret_refused_un_echoed(self):
        watch_spec, receipt = _alert_watch()
        spec = _spec(watch_spec)
        refused = _plan(spec, receipt, recipient_ref=SECRET)
        self.assertFalse(refused.ok)
        self.assertNotIn("supersecretvalue123",
                         json.dumps(refused.as_dict()))
        poisoned = copy.deepcopy(receipt)
        poisoned["note"] = SECRET
        payload, blockers = watch_digest_payload(poisoned)
        self.assertIsNone(payload)
        self.assertTrue(any(
            b.startswith("secret_like_input_refused_at:")
            for b in blockers), blockers)
        self.assertNotIn("supersecretvalue123",
                         json.dumps(blockers))
        planned = _plan(spec, receipt)
        done = attempt_delivery(
            spec, receipt, planned.chain,
            sender=lambda env: {"status": "acked",
                                "ack_ref": SECRET},
            authorize=True, now=NOW + 101)
        self.assertNotIn("supersecretvalue123",
                         json.dumps(done.as_dict()))


class CliTests(unittest.TestCase):
    def test_cli_plan_verify_no_send(self):
        watch_spec, receipt = _alert_watch()
        spec = _spec(watch_spec)
        with tempfile.TemporaryDirectory() as tmp:
            paths = {}
            for name, payload in (("spec", spec),
                                  ("watch", receipt)):
                paths[name] = os.path.join(tmp, name + ".json")
                with open(paths[name], "w") as handle:
                    json.dump(payload, handle)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main([
                    "--spec-json", paths["spec"],
                    "--watch-receipt-json", paths["watch"],
                    "--channel", "chat",
                    "--recipient-ref-sha256", RECIPIENT_SHA,
                    "--now", str(NOW + 100), "--json"])
            self.assertEqual(code, 0, out.getvalue())
            chain = json.loads(out.getvalue())["chain"]
            chain_path = os.path.join(tmp, "chain.json")
            with open(chain_path, "w") as handle:
                json.dump(chain, handle)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main([
                    "--spec-json", paths["spec"],
                    "--verify-chain-json", chain_path])
            self.assertEqual(code, 0, out.getvalue())
            self.assertIn("verify_ok=true", out.getvalue())
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                main(["--send"])

    def test_docs_and_census(self):
        doc = pathlib.Path(
            "docs/CEILING_PIN_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_"
            "DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_"
            "DELIVERY.md").read_bytes()
        self.assertGreater(len(doc), 10_240)
        self.assertIn(b"CI-unproven", doc)
        self.assertIn(b"1187", doc)
        self.assertIn(b"ack", doc.lower())
        for name in ("README.md", "docs/SUITE_RUNTIME.md",
                     "ARCHITECTURE.md"):
            self.assertGreater(
                pathlib.Path(name).stat().st_size, 10_240, name)


if __name__ == "__main__":
    unittest.main()


class AckedProofAndPartialTests(unittest.TestCase):
    def _planned(self):
        watch_spec, receipt = _alert_watch()
        spec = _spec(watch_spec)
        planned = plan_delivery(
            spec, receipt, "chat", recipient_ref=RECIPIENT,
            now=NOW + 20)
        self.assertTrue(planned.ok, planned.blockers)
        return spec, receipt, planned

    def test_acked_proof_distinct_from_received(self):
        self.assertEqual(
            PROOF_LEVELS,
            ("encoded", "handed_off", "received", "acked"))
        spec, receipt, planned = self._planned()
        sent = attempt_delivery(
            spec, receipt, planned.chain,
            sender=lambda env: {"status": "acked",
                                "proof": "acked",
                                "ack_ref": "ack-1"},
            authorize=True, now=NOW + 21)
        self.assertTrue(sent.ok, sent.blockers)
        self.assertEqual(sent.receipts[-1]["proof_level"],
                         "acked")
        self.assertFalse(sent.receipts[-1]["ack_means_fixed"])
        chain = list(sent.chain)
        verdict = verify_delivery_chain(spec, chain, receipt)
        self.assertTrue(verdict.ok, verdict.blockers)
        # acked proof without ack ref downgrades, never claims
        spec2, receipt2, planned2 = self._planned()
        sent2 = attempt_delivery(
            spec2, receipt2,
            planned2.chain,
            sender=lambda env: {"status": "acked",
                                "proof": "acked"},
            authorize=True, now=NOW + 21)
        self.assertEqual(sent2.receipts[-1]["proof_level"],
                         "handed_off")

    def test_partial_ack_retry_then_dead_letter(self):
        spec, receipt, planned = self._planned()
        chain = list(planned.chain)
        calls = []
        def partial_sender(env):
            calls.append(env)
            return {"status": "partial",
                    "proof": "received",
                    "ack_ref": "part-1", "retryable": True}
        sent = attempt_delivery(
            spec, receipt, chain, sender=partial_sender,
            authorize=True, now=NOW + 21)
        self.assertFalse(sent.ok)
        self.assertEqual(sent.outcome, "partial")
        self.assertEqual(sent.receipts[-1]["state"], "partial")
        self.assertIsNotNone(
            sent.receipts[-1]["next_retry_at"])
        chain = list(sent.chain)
        verdict = verify_delivery_chain(spec, chain, receipt)
        self.assertTrue(verdict.ok, verdict.blockers)
        # early retry refuses, sender not called again
        early = attempt_delivery(
            spec, receipt, chain, sender=partial_sender,
            authorize=True, now=NOW + 22)
        self.assertIn("retry_not_due", early.blockers)
        self.assertEqual(len(calls), 1)

    def test_payload_carries_below_threshold_movement(self):
        watch_spec, receipt = _alert_watch()
        payload, blockers = watch_digest_payload(receipt)
        self.assertEqual(blockers, ())
        for field in ("verdict_transition_named",
                      "chain_head_changed_named",
                      "receipt_count_delta_named"):
            self.assertIn(field, payload)
        self.assertEqual(
            payload["verdict_transition_named"],
            receipt["below_threshold"][
                "verdict_transition_named"])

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
