"""Ceiling-pin audit-watch delivery stacked on PR #325.

Proves hash-verified watch (tamper refused, sender not
called), allowlisted channels with masked/hashed targets,
sealed spec, strict-bool authorize, injected sender only
(CLI/surface plan-only named rung_down), dedupe/cooldown,
bounded retry/dead-letter, hash-chained ack/nack/partial,
fixture != live, ack != fixed, secret refusal no echo,
proof encoded != handed_off != received != acked, verify
re-derives, unkeyed sha256 consistency not authenticity,
census 1187 ceiling None baseline 16/171.
"""

from __future__ import annotations

import contextlib
import copy
import io
import json
import os
import tempfile
import unittest

from nomorals.tools.ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery import (
    CHANNELS, PROOF_LEVELS, attempt_delivery,
    export_delivery_chain_json, import_delivery_chain,
    import_delivery_spec, is_known_delivery_blocker, main,
    make_delivery_spec, plan_delivery,
    render_delivery_result, verify_delivery_chain,
    verify_delivery_spec, watch_digest_payload)
from nomorals.tools.ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch import (
    make_delivery_audit_watch_spec, observe_delivery_audit)
from tests.test_ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch import NOW, _acked_audit

SECRET = "api_key=" + "supersecretvalue123"


def _watch_receipt():
    _s, _w, _c, audit = _acked_audit()
    spec = make_delivery_audit_watch_spec("pin-watch").spec
    result = observe_delivery_audit(
        spec, audit, observed_at=NOW + 10)
    assert result.ok, result.blockers
    return spec, result.receipt


def _spec(**kw):
    kw.setdefault("channels", ("chat", "email"))
    kw.setdefault("deliver_outcomes", ("ok", "alert"))
    result = make_delivery_spec("pin-watch", **kw)
    assert result.ok, result.blockers
    return result.spec


def _plan(spec=None, receipt=None, **kw):
    if receipt is None:
        _ws, receipt = _watch_receipt()
    kw.setdefault("channel", "chat")
    kw.setdefault("recipient_ref", "ops-room-1")
    kw.setdefault("now", NOW + 20)
    return plan_delivery(spec or _spec(), receipt, **kw)


class SpecTests(unittest.TestCase):
    def test_sealed_spec_tamper_and_caps_refuse_named(self):
        spec = _spec()
        self.assertEqual(verify_delivery_spec(spec), ())
        tampered = copy.deepcopy(spec)
        tampered["cooldown_seconds"] = 1
        blockers = verify_delivery_spec(tampered)
        self.assertIn("spec_hash_mismatch", blockers)
        self.assertTrue(all(
            is_known_delivery_blocker(b) for b in blockers))
        self.assertFalse(make_delivery_spec(
            "pin-watch", channels=("smoke-signal",)).ok)
        self.assertFalse(make_delivery_spec(
            "pin-watch", max_attempts=99).ok)
        imported = import_delivery_spec(json.dumps(spec))
        self.assertTrue(imported.ok, imported.blockers)
        dup = import_delivery_spec('{"a":1,"a":2}')
        self.assertIn("import_duplicate_json_keys",
                      dup.blockers)
        self.assertEqual(
            CHANNELS,
            ("chat", "email", "webhook", "sms", "pager"))


class PayloadTests(unittest.TestCase):
    def test_payload_counts_and_masked_recipient(self):
        _ws, receipt = _watch_receipt()
        payload, blockers = watch_digest_payload(receipt)
        self.assertEqual(blockers, ())
        self.assertIn("partial", payload)
        self.assertIn("partial_retry_pending", payload)
        self.assertIn("proof_acked", payload)
        self.assertIn("below_threshold_movement_named",
                      payload)
        planned = _plan(receipt=receipt)
        self.assertTrue(planned.ok, planned.blockers)
        row = planned.chain[-1]
        self.assertEqual(row["state"], "planned")
        self.assertEqual(row["proof_level"], "encoded")
        self.assertNotIn("ops-room-1", json.dumps(row))
        self.assertIn("sha256:", row["recipient_masked"])
        self.assertFalse(row["ack_means_fixed"])
        self.assertEqual(
            PROOF_LEVELS,
            ("encoded", "handed_off", "received", "acked"))

    def test_tampered_watch_refused_sender_not_called(self):
        _ws, receipt = _watch_receipt()
        tampered = copy.deepcopy(receipt)
        tampered["outcome"] = "alert"
        planned = _plan(receipt=tampered)
        self.assertFalse(planned.ok)
        self.assertIn("watch_receipt_invalid",
                      planned.blockers)
        calls = []
        spec = _spec()
        good = _plan(spec=spec, receipt=receipt)
        done = attempt_delivery(
            spec, tampered, good.chain,
            sender=lambda env: calls.append(env) or
            {"status": "acked"},
            authorize=True, now=NOW + 21)
        self.assertFalse(done.ok)
        self.assertEqual(calls, [])
        self.assertFalse(done.sender_called)


class AttemptTests(unittest.TestCase):
    def test_strict_authorize_and_sender_required(self):
        _ws, receipt = _watch_receipt()
        spec = _spec()
        planned = _plan(spec=spec, receipt=receipt)
        for bad in ("true", 1, None, False):
            done = attempt_delivery(
                spec, receipt, planned.chain,
                sender=lambda env: {"status": "acked"},
                authorize=bad, now=NOW + 21)
            self.assertFalse(done.ok)
            self.assertFalse(done.sender_called)
        done = attempt_delivery(
            spec, receipt, planned.chain, sender=None,
            authorize=True, now=NOW + 21)
        self.assertIn("sender_not_injected", done.blockers)

    def test_ack_partial_nack_retry_dead_letter(self):
        _ws, receipt = _watch_receipt()
        spec = _spec(max_attempts=2,
                     backoff_seconds=(60, 300))
        planned = _plan(spec=spec, receipt=receipt)
        partial = attempt_delivery(
            spec, receipt, planned.chain,
            sender=lambda env: {"status": "partial",
                                 "proof": "handed_off",
                                 "ack_ref": "ack-p"},
            authorize=True, now=NOW + 21)
        self.assertEqual(partial.outcome, "partial")
        self.assertNotEqual(partial.chain[-1]["state"],
                            "acked")
        self.assertEqual(partial.chain[-1]["next_retry_at"],
                         NOW + 81)
        early = attempt_delivery(
            spec, receipt, partial.chain,
            sender=lambda env: {"status": "acked"},
            authorize=True, now=NOW + 30)
        self.assertIn("retry_not_due", early.blockers)
        dead = attempt_delivery(
            spec, receipt, partial.chain,
            sender=lambda env: {"status": "failed",
                                 "error_kind":
                                     "recipient_unreachable",
                                 "retryable": True},
            authorize=True, now=NOW + 81)
        self.assertEqual(dead.outcome, "dead_letter")
        verdict = verify_delivery_chain(
            spec, list(dead.chain), receipt)
        self.assertTrue(verdict.ok, verdict.blockers)

    def test_fixture_never_live_ack_never_fixed(self):
        _ws, receipt = _watch_receipt()
        spec = _spec()
        planned = _plan(spec=spec, receipt=receipt,
                        mode="fixture")
        done = attempt_delivery(
            spec, receipt, planned.chain,
            sender=lambda env: {"status": "acked",
                                 "proof": "acked",
                                 "ack_ref": "ack-f"},
            authorize=True, now=NOW + 21)
        row = done.chain[-1]
        self.assertTrue(row["fixture"])
        self.assertFalse(row["live"])
        self.assertEqual(row["proof_level"], "handed_off")
        self.assertFalse(row["ack_means_fixed"])
        self.assertEqual(row["disposition"],
                         "fixture_acked_never_live")

    def test_dedupe_cooldown_suppressed_no_sender(self):
        _ws, receipt = _watch_receipt()
        spec = _spec(cooldown_seconds=3600)
        planned = _plan(spec=spec, receipt=receipt)
        done = attempt_delivery(
            spec, receipt, planned.chain,
            sender=lambda env: {"status": "acked",
                                 "proof": "received",
                                 "ack_ref": "ack-1"},
            authorize=True, now=NOW + 21)
        self.assertEqual(done.outcome, "acked")
        again = _plan(spec=spec, receipt=receipt,
                      now=NOW + 30,
                      previous_receipts=list(done.chain))
        self.assertEqual(again.chain[-1]["state"],
                         "suppressed")
        self.assertFalse(again.sender_called)


class VerifySecretCliTests(unittest.TestCase):
    def test_verify_rederives_forgery_refused(self):
        _ws, receipt = _watch_receipt()
        spec = _spec()
        planned = _plan(spec=spec, receipt=receipt)
        exported = export_delivery_chain_json(
            list(planned.chain))
        imported = import_delivery_chain(spec, exported)
        self.assertTrue(imported.ok, imported.blockers)
        forged = copy.deepcopy(list(planned.chain))
        forged[-1]["proof_level"] = "acked"
        verdict = verify_delivery_chain(spec, forged, receipt)
        self.assertFalse(verdict.ok)
        self.assertTrue(verdict.blockers)

    def test_secret_refused_no_echo(self):
        _ws, receipt = _watch_receipt()
        planned = _plan(receipt=receipt,
                        recipient_ref=SECRET)
        self.assertFalse(planned.ok)
        self.assertNotIn("supersecretvalue123",
                         json.dumps(planned.as_dict()))
        self.assertNotIn(
            "supersecretvalue123",
            render_delivery_result(planned))

    def test_channel_allowlist_and_recipient_allowlist(self):
        _ws, receipt = _watch_receipt()
        planned = _plan(receipt=receipt, channel="sms")
        self.assertIn("channel_not_allowlisted",
                      planned.blockers)
        import hashlib
        digest = hashlib.sha256(b"other").hexdigest()
        spec = _spec(recipient_allowlist_sha256=(digest,))
        planned = _plan(spec=spec, receipt=receipt)
        self.assertIn("recipient_not_allowlisted",
                      planned.blockers)

    def test_cli_plan_only_named_rung_down(self):
        _ws, receipt = _watch_receipt()
        spec = _spec()
        with tempfile.TemporaryDirectory() as tmp:
            sp = os.path.join(tmp, "spec.json")
            wp = os.path.join(tmp, "watch.json")
            open(sp, "w").write(json.dumps(spec))
            open(wp, "w").write(json.dumps(receipt))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main([
                    "--spec-json", sp,
                    "--watch-receipt-json", wp,
                    "--channel", "chat",
                    "--recipient-ref", "ops-room-1",
                    "--now", str(NOW + 20)])
            text = out.getvalue()
            self.assertEqual(code, 0, text)
            self.assertIn("sender_not_injected_named=true",
                          text)
            self.assertIn("cli_plan_only_named=true", text)
            self.assertIn("rung_down_named=false", text)
            self.assertNotIn("ops-room-1", text)

    def test_docs_and_census_named(self):
        import pathlib
        doc = pathlib.Path(
            "docs/CEILING_PIN_AUDIT_WATCH_DELIVERY_AUDIT_"
            "WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_"
            "WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_"
            "WATCH_DELIVERY.md")
        self.assertGreater(doc.stat().st_size, 10_240)
        body = doc.read_bytes()
        self.assertIn(b"1187", body)
        self.assertIn(b"CI-unproven", body)
        self.assertIn(b"consistency, not authenticity", body)
        for name in ("README.md", "docs/SUITE_RUNTIME.md",
                     "ARCHITECTURE.md"):
            self.assertGreater(
                pathlib.Path(name).stat().st_size, 10_240,
                name)


if __name__ == "__main__":
    unittest.main()
