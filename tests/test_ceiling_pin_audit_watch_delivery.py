"""Ceiling-pin audit watch delivery: injected-sender seam.

Stacked on PR #144's receipt-only watch. These tests prove the
delivery spec is sealed with a closed channel allowlist and a
bounded retry plan, recipient refs are hashed and never echoed
(secret-shaped input refuses un-echoed), the payload is only the
closed-vocab watch digest, dedupe/cooldown suppress without
calling the sender, strict authorization and an injected sender
are both required (no built-in send), planned/attempted/acked/
failed/dead-letter receipts hash-chain with proof ordered
encoded < handed_off < received, an ack never means fixed,
fixture attempts are labelled and never live, retry timing
comes from the injected clock, and verify re-derives the chain
— census byte-identical, no --send flag.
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

from nomorals.tools.ceiling_pin_audit_watch import observe_ledger
from nomorals.tools.ceiling_pin_audit_watch_delivery import (
    CHANNELS,
    PROOF_LEVELS,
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
from tests.test_ceiling_pin_audit_watch import (
    T0,
    _baseline,
    _ledger_one,
    _spec as _watch_spec,
)

RECIPIENT = "ops-oncall-primary"
NOW = T0 + 7200


def _alert_receipt():
    spec = _watch_spec()
    baseline = _baseline(spec=spec)
    result = observe_ledger(spec, _ledger_one(), T0 + 3600,
                            baseline.receipt)
    assert result.outcome == "alert", result.as_dict()
    return spec, result.receipt


def _spec(**kwargs):
    kwargs.setdefault("channels", ["chat", "email"])
    result = make_delivery_spec("ceiling-pin", **kwargs)
    assert result.ok, result.blockers
    return result.spec


def _plan(spec=None, receipt=None, chain=(), now=NOW, **kwargs):
    kwargs.setdefault("recipient_ref", RECIPIENT)
    return plan_delivery(spec or _spec(),
                         receipt or _alert_receipt()[1],
                         kwargs.pop("channel", "chat"),
                         now=now, previous_receipts=chain,
                         **kwargs)


def _reseal(body):
    body = {k: v for k, v in body.items()
            if k != "receipt_sha256"}
    body["receipt_sha256"] = hashlib.sha256(json.dumps(
        body, sort_keys=True,
        separators=(",", ":")).encode()).hexdigest()
    return body


class DeliverySpecTests(unittest.TestCase):
    def test_spec_mints_sealed_with_allowlist_and_bounds(self):
        spec = _spec()
        self.assertEqual(verify_delivery_spec(spec), ())
        self.assertEqual(spec["channels"], ["chat", "email"])
        self.assertEqual(spec["deliver_outcomes"], ["alert"])
        self.assertFalse(spec["honesty"]["built_in_send"])
        self.assertFalse(spec["honesty"]["ack_means_fixed"])

    def test_spec_refuses_bad_channels_outcomes_bounds(self):
        bad = make_delivery_spec(
            "Bad Id!", channels=["smoke-signal"],
            deliver_outcomes=["blocked"], cooldown_seconds=-1,
            max_attempts=99, backoff_seconds=[0])
        self.assertFalse(bad.ok)
        for blocker in ("spec_watch_id_malformed",
                        "spec_channels_invalid",
                        "spec_outcomes_invalid",
                        "spec_cooldown_invalid",
                        "spec_max_attempts_invalid",
                        "spec_backoff_invalid"):
            self.assertIn(blocker, bad.blockers)

    def test_spec_tamper_and_rehashed_honesty_strip_refuse(self):
        spec = _spec()
        edited = copy.deepcopy(spec)
        edited["channels"].append("sms")
        self.assertIn("spec_hash_mismatch",
                      verify_delivery_spec(edited))
        stripped = copy.deepcopy(spec)
        stripped["honesty"]["built_in_send"] = True
        body = {k: v for k, v in stripped.items()
                if k != "spec_sha256"}
        stripped["spec_sha256"] = hashlib.sha256(json.dumps(
            body, sort_keys=True,
            separators=(",", ":")).encode()).hexdigest()
        self.assertIn("spec_honesty_mismatch",
                      verify_delivery_spec(stripped))

    def test_channel_vocabulary_is_closed(self):
        self.assertEqual(
            CHANNELS, ("chat", "email", "webhook", "sms", "pager"))
        result = _plan(channel="sms")
        self.assertIn("channel_not_allowlisted", result.blockers)
        result = _plan(channel="carrier-pigeon")
        self.assertIn("channel_unknown", result.blockers)


class PayloadAndRecipientTests(unittest.TestCase):
    def test_payload_is_closed_vocab_digest_only(self):
        _, receipt = _alert_receipt()
        payload, blockers = watch_digest_payload(receipt)
        self.assertEqual(blockers, ())
        self.assertEqual(payload["outcome"], "alert")
        self.assertEqual(
            [e["event"] for e in payload["events"]],
            ["no_change", "stale_trail"])
        for event in payload["events"]:
            self.assertEqual(set(event),
                             {"event", "severity", "alert"})
        self.assertNotIn("detail", json.dumps(payload))
        self.assertNotIn("blockers", payload)

    def test_tampered_watch_receipt_refuses(self):
        _, receipt = _alert_receipt()
        forged = copy.deepcopy(receipt)
        forged["outcome"] = "ok"
        result = _plan(receipt=forged)
        self.assertIn("watch_receipt_invalid", result.blockers)
        self.assertFalse(result.sender_called)

    def test_ok_outcome_not_deliverable_by_default(self):
        result = _plan(receipt=_baseline().receipt)
        self.assertIn("outcome_not_deliverable", result.blockers)

    def test_recipient_hashed_and_never_echoed(self):
        result = _plan()
        self.assertTrue(result.ok, result.blockers)
        digest = hashlib.sha256(RECIPIENT.encode()).hexdigest()
        receipt = result.receipts[-1]
        self.assertEqual(receipt["recipient_ref_sha256"], digest)
        for surface in (json.dumps(result.as_dict()),
                        render_delivery_result(result)):
            self.assertNotIn(RECIPIENT, surface)

    def test_prehashed_recipient_ref_accepted_and_checked(self):
        digest = hashlib.sha256(RECIPIENT.encode()).hexdigest()
        result = _plan(recipient_ref=None,
                       recipient_ref_sha256=digest)
        self.assertTrue(result.ok, result.blockers)
        mismatch = _plan(recipient_ref_sha256="0" * 64)
        self.assertIn("recipient_ref_hash_mismatch",
                      mismatch.blockers)
        missing = _plan(recipient_ref=None)
        self.assertIn("recipient_ref_missing", missing.blockers)

    def test_secret_like_recipient_refused_without_echo(self):
        secret = "token=supersecretvalue123"
        result = _plan(recipient_ref=secret)
        self.assertIn("secret_like_input_refused", result.blockers)
        self.assertNotIn("supersecretvalue123",
                         json.dumps(result.as_dict()))
        self.assertNotIn("supersecretvalue123",
                         render_delivery_result(result))

    def test_watch_binding_mismatch_refuses(self):
        _, receipt = _alert_receipt()
        spec = _spec(watch_spec_sha256="a" * 64)
        result = _plan(spec=spec, receipt=receipt)
        self.assertIn("watch_spec_mismatch", result.blockers)


class PlanDedupeCooldownTests(unittest.TestCase):
    def test_plan_receipt_shape_and_proof_encoded(self):
        result = _plan()
        receipt = result.receipts[-1]
        self.assertEqual(receipt["state"], "planned")
        self.assertEqual(receipt["proof_level"], "encoded")
        self.assertEqual(receipt["attempt"], 0)
        self.assertTrue(receipt["live"])
        self.assertFalse(receipt["fixture"])
        self.assertFalse(receipt["ack_means_fixed"])
        self.assertEqual(receipt["underlying_outcome"], "alert")
        verdict = verify_delivery_chain(
            _spec(), list(result.chain), _alert_receipt()[1])
        self.assertTrue(verdict.ok, verdict.blockers)

    def test_duplicate_inside_cooldown_suppressed(self):
        first = _plan()
        second = _plan(chain=first.chain, now=NOW + 60)
        self.assertEqual(second.outcome, "suppressed")
        self.assertEqual(second.receipts[-1]["disposition"],
                         "suppressed_cooldown")
        self.assertFalse(second.sender_called)
        verdict = verify_delivery_chain(_spec(),
                                        list(second.chain))
        self.assertTrue(verdict.ok, verdict.blockers)

    def test_replan_after_cooldown_allowed(self):
        first = _plan()
        second = _plan(chain=first.chain, now=NOW + 3600)
        self.assertTrue(second.ok, second.blockers)
        self.assertEqual(second.receipts[-1]["state"], "planned")

    def test_clock_regression_and_bad_now_refuse(self):
        first = _plan()
        regressed = _plan(chain=first.chain, now=NOW - 1)
        self.assertIn("chain_clock_regression",
                      regressed.blockers)
        self.assertIn("now_invalid", _plan(now="soon").blockers)
        self.assertIn("mode_unknown",
                      _plan(mode="staging").blockers)

    def test_tampered_previous_chain_refuses(self):
        first = _plan()
        chain = [copy.deepcopy(first.chain[0])]
        chain[0]["channel"] = "email"
        result = _plan(chain=chain, now=NOW + 7200)
        self.assertIn("chain_hash_mismatch", result.blockers)


class AttemptTests(unittest.TestCase):
    def _attempt(self, sender, chain=None, now=NOW + 10,
                 authorize=True, **kwargs):
        if chain is None:
            chain = _plan().chain
        return attempt_delivery(
            _spec(), _alert_receipt()[1], chain, sender=sender,
            authorize=authorize, now=now, **kwargs)

    def test_strict_authorize_required_sender_not_called(self):
        calls = []
        for authorize, blocker in (
                (None, "authorization_required"),
                (False, "authorization_required"),
                (1, "authorization_not_strict_bool"),
                ("yes", "authorization_not_strict_bool")):
            result = self._attempt(
                lambda env: calls.append(env) or
                {"status": "acked"}, authorize=authorize)
            self.assertIn(blocker, result.blockers)
            self.assertFalse(result.sender_called)
        self.assertEqual(calls, [])

    def test_no_builtin_sender_fallback(self):
        result = self._attempt(None)
        self.assertIn("sender_not_injected", result.blockers)
        result = self._attempt("chat-client")
        self.assertIn("sender_not_callable", result.blockers)

    def test_acked_received_proof_and_ack_not_fixed(self):
        seen = {}

        def sender(envelope):
            seen.update(envelope)
            return {"status": "acked", "proof": "received",
                    "ack_ref": "provider-ack-42"}

        result = self._attempt(sender)
        self.assertTrue(result.ok, result.blockers)
        self.assertEqual([r["state"] for r in result.receipts],
                         ["attempted", "acked"])
        acked = result.receipts[-1]
        self.assertEqual(acked["proof_level"], "received")
        self.assertEqual(acked["disposition"], "acked_not_fixed")
        self.assertFalse(acked["ack_means_fixed"])
        self.assertEqual(acked["underlying_outcome"], "alert")
        self.assertEqual(
            acked["ack_ref_sha256"],
            hashlib.sha256(b"provider-ack-42").hexdigest())
        self.assertNotIn("provider-ack-42",
                         json.dumps(result.as_dict()))
        self.assertNotIn(RECIPIENT, json.dumps(seen))
        self.assertEqual(seen["recipient_ref_sha256"],
                         acked["recipient_ref_sha256"])
        verdict = verify_delivery_chain(
            _spec(), list(result.chain), _alert_receipt()[1])
        self.assertTrue(verdict.ok, verdict.blockers)

    def test_received_claim_without_ack_ref_downgraded(self):
        result = self._attempt(
            lambda env: {"status": "acked", "proof": "received"})
        self.assertEqual(result.receipts[-1]["proof_level"],
                         "handed_off")

    def test_acked_duplicate_suppressed_after_ack(self):
        result = self._attempt(lambda env: {"status": "acked"})
        again = _plan(chain=result.chain, now=NOW + 99999)
        self.assertEqual(again.outcome, "suppressed")
        self.assertEqual(again.receipts[-1]["disposition"],
                         "suppressed_duplicate_acked")

    def test_terminal_chain_cannot_attempt_again(self):
        result = self._attempt(lambda env: {"status": "acked"})
        again = self._attempt(lambda env: {"status": "acked"},
                              chain=result.chain, now=NOW + 20)
        self.assertIn("delivery_terminal", again.blockers)
        self.assertFalse(again.sender_called)

    def test_sender_exception_is_bounded_failure_no_echo(self):
        def sender(envelope):
            raise RuntimeError("token=supersecretvalue123 boom")

        result = self._attempt(sender)
        failed = result.receipts[-1]
        self.assertEqual(failed["state"], "failed")
        self.assertEqual(failed["error_kind"], "sender_exception")
        self.assertEqual(failed["proof_level"], "encoded")
        self.assertNotIn("supersecretvalue123",
                         json.dumps(result.as_dict()))

    def test_sender_result_outside_closed_shape_refused(self):
        for raw in ({"status": "acked", "message": "hi"},
                    {"status": "maybe"},
                    {"status": "failed",
                     "error_kind": "free text error"},
                    {"status": "acked",
                     "ack_ref": "api_key=supersecretvalue123"},
                    "acked"):
            result = self._attempt(lambda env, r=raw: r)
            failed = result.receipts[-1]
            self.assertEqual(failed["error_kind"],
                             "sender_result_invalid", raw)
            self.assertNotIn("supersecretvalue123",
                             json.dumps(result.as_dict()))


class RetryDeadLetterFixtureTests(unittest.TestCase):
    def _fail(self, chain, now, **raw):
        raw.setdefault("status", "failed")
        raw.setdefault("error_kind", "sender_timeout")
        return attempt_delivery(
            _spec(), _alert_receipt()[1], chain,
            sender=lambda env: dict(raw), authorize=True, now=now)

    def test_retry_schedule_from_injected_clock(self):
        result = self._fail(_plan().chain, NOW + 10)
        failed = result.receipts[-1]
        self.assertEqual(failed["state"], "failed")
        self.assertEqual(failed["next_retry_at"], NOW + 10 + 60)
        early = self._fail(result.chain, NOW + 30)
        self.assertIn("retry_not_due", early.blockers)
        self.assertFalse(early.sender_called)
        due = attempt_delivery(
            _spec(), _alert_receipt()[1], result.chain,
            sender=lambda env: {"status": "acked"},
            authorize=True, now=NOW + 70)
        self.assertTrue(due.ok, due.blockers)
        self.assertEqual(due.receipts[-1]["attempt"], 2)

    def test_exhaustion_lands_dead_letter_terminally(self):
        chain = _plan().chain
        now = NOW
        for backoff in (60, 300, 900):
            result = self._fail(chain, now + 10)
            chain = result.chain
            now = result.receipts[-1]["next_retry_at"] or now
        self.assertEqual(result.outcome, "dead_letter")
        self.assertEqual(result.receipts[-1]["disposition"],
                         "dead_letter_exhausted")
        self.assertEqual(result.receipts[-1]["attempt"], 3)
        again = self._fail(chain, NOW + 99999)
        self.assertIn("delivery_terminal", again.blockers)
        verdict = verify_delivery_chain(_spec(), list(chain))
        self.assertTrue(verdict.ok, verdict.blockers)

    def test_non_retryable_failure_dead_letters_immediately(self):
        result = self._fail(_plan().chain, NOW + 10,
                            error_kind="recipient_unreachable",
                            retryable=False)
        self.assertEqual(result.outcome, "dead_letter")
        self.assertEqual(result.receipts[-1]["disposition"],
                         "dead_letter_non_retryable")

    def test_fixture_labelled_never_live_proof_capped(self):
        planned = _plan(mode="fixture")
        result = attempt_delivery(
            _spec(), _alert_receipt()[1], planned.chain,
            sender=lambda env: {"status": "acked",
                                "proof": "received",
                                "ack_ref": "fixture-ack"},
            authorize=True, now=NOW + 10)
        acked = result.receipts[-1]
        self.assertTrue(acked["fixture"])
        self.assertFalse(acked["live"])
        self.assertEqual(acked["proof_level"], "handed_off")
        self.assertEqual(acked["disposition"],
                         "fixture_acked_never_live")
        verdict = verify_delivery_chain(_spec(),
                                        list(result.chain))
        self.assertTrue(verdict.ok, verdict.blockers)

    def test_fixture_ack_never_suppresses_live(self):
        planned = _plan(mode="fixture")
        fixture = attempt_delivery(
            _spec(), _alert_receipt()[1], planned.chain,
            sender=lambda env: {"status": "acked"},
            authorize=True, now=NOW + 10)
        live = _plan(chain=fixture.chain, now=NOW + 20)
        self.assertTrue(live.ok, live.blockers)
        self.assertEqual(live.receipts[-1]["state"], "planned")

    def test_mode_mismatch_refuses(self):
        planned = _plan(mode="fixture")
        result = attempt_delivery(
            _spec(), _alert_receipt()[1], planned.chain,
            sender=lambda env: {"status": "acked"},
            authorize=True, now=NOW + 10, mode="live")
        self.assertIn("delivery_mode_mismatch", result.blockers)
        self.assertFalse(result.sender_called)


class VerifyChainTests(unittest.TestCase):
    def _acked_chain(self):
        planned = _plan()
        result = attempt_delivery(
            _spec(), _alert_receipt()[1], planned.chain,
            sender=lambda env: {"status": "acked",
                                "proof": "received",
                                "ack_ref": "ack-1"},
            authorize=True, now=NOW + 10)
        assert result.ok, result.blockers
        return [copy.deepcopy(r) for r in result.chain]

    def test_proof_ordering_constant(self):
        self.assertEqual(PROOF_LEVELS,
                         ("encoded", "handed_off", "received"))

    def test_rehashed_ack_claimed_fixed_refuses(self):
        chain = self._acked_chain()
        chain[-1]["ack_means_fixed"] = True
        chain[-1] = _reseal(chain[-1])
        verdict = verify_delivery_chain(_spec(), chain)
        self.assertIn("chain_ack_claimed_fixed", verdict.blockers)

    def test_rehashed_payload_softening_refuses(self):
        chain = self._acked_chain()
        for receipt in chain:
            receipt["payload"]["outcome"] = "ok"
            receipt["payload_sha256"] = hashlib.sha256(
                json.dumps(receipt["payload"], sort_keys=True,
                           separators=(",", ":")).encode()
            ).hexdigest()
        # Rechain linkage so only re-derivation can catch it.
        prev = None
        for receipt in chain:
            receipt["prev_receipt_sha256"] = prev
            receipt = _reseal(receipt)
            prev = receipt["receipt_sha256"]
        verdict = verify_delivery_chain(
            _spec(), chain, _alert_receipt()[1])
        self.assertFalse(verdict.ok)
        self.assertTrue(any(
            b.startswith("delivery_receipt_mismatch")
            or b == "chain_dedupe_mismatch"
            for b in verdict.blockers), verdict.blockers)

    def test_broken_linkage_and_sequence_refuse(self):
        chain = self._acked_chain()
        chain[1]["prev_receipt_sha256"] = "0" * 64
        chain[1] = _reseal(chain[1])
        verdict = verify_delivery_chain(_spec(), chain)
        self.assertIn("chain_broken_linkage", verdict.blockers)

    def test_received_without_ack_ref_refuses(self):
        chain = self._acked_chain()
        chain[-1]["ack_ref_sha256"] = None
        chain[-1] = _reseal(chain[-1])
        verdict = verify_delivery_chain(_spec(), chain)
        self.assertIn("chain_received_without_ack",
                      verdict.blockers)

    def test_export_import_round_trip_and_duplicate_keys(self):
        chain = self._acked_chain()
        exported = export_delivery_chain_json(chain)
        self.assertIsNotNone(exported)
        imported = import_delivery_chain(_spec(), exported)
        self.assertTrue(imported.ok, imported.blockers)
        self.assertEqual(list(imported.chain), chain)
        dup = import_delivery_chain(
            _spec(), '[{"state": "planned", "state": "acked"}]')
        self.assertIn("import_duplicate_json_keys", dup.blockers)

    def test_all_blockers_are_known_vocabulary(self):
        results = [
            _plan(channel="sms"), _plan(recipient_ref=None),
            make_delivery_spec("x", channels=[]),
        ]
        for result in results:
            for blocker in result.blockers:
                self.assertTrue(
                    is_known_delivery_blocker(blocker), blocker)


class CliTests(unittest.TestCase):
    def _write(self, directory, name, value):
        path = os.path.join(directory, name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(value if isinstance(value, str)
                     else json.dumps(value))
        return path

    def test_cli_make_spec_plan_verify_no_send(self):
        _, receipt = _alert_receipt()
        with tempfile.TemporaryDirectory() as directory:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(["--make-spec", "--watch-id",
                             "ceiling-pin", "--channels",
                             "chat,email"])
            self.assertEqual(code, 0)
            spec = json.loads(out.getvalue())
            spec_path = self._write(directory, "spec.json", spec)
            watch_path = self._write(directory, "watch.json",
                                     receipt)
            digest = hashlib.sha256(
                RECIPIENT.encode()).hexdigest()
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(["--spec-json", spec_path,
                             "--watch-receipt-json", watch_path,
                             "--channel", "chat",
                             "--recipient-ref-sha256", digest,
                             "--now", str(NOW)])
            self.assertEqual(code, 0, out.getvalue())
            self.assertIn("state=planned", out.getvalue())
            self.assertNotIn(RECIPIENT, out.getvalue())
            planned = json.loads(out.getvalue().splitlines()[-1])
            chain_path = self._write(directory, "chain.json",
                                     [planned])
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main(["--spec-json", spec_path,
                             "--verify-chain-json", chain_path])
            self.assertEqual(code, 0, out.getvalue())
            self.assertIn("verify_ok=true", out.getvalue())

    def test_cli_has_no_send_apply_write_out_flags(self):
        for flag in ("--send", "--apply", "--write", "--out"):
            with contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    main([flag])

    def test_cli_never_writes_census(self):
        census = os.path.join(os.path.dirname(__file__),
                              "registry_census.py")
        with open(census, "rb") as fh:
            before = fh.read()
        with contextlib.redirect_stdout(io.StringIO()):
            main(["--make-spec"])
        with open(census, "rb") as fh:
            self.assertEqual(fh.read(), before)

    def test_import_spec_strict(self):
        spec = _spec()
        imported = import_delivery_spec(json.dumps(spec))
        self.assertTrue(imported.ok, imported.blockers)
        dup = import_delivery_spec(
            '{"watch_id": "a", "watch_id": "b"}')
        self.assertIn("import_duplicate_json_keys", dup.blockers)


if __name__ == "__main__":
    unittest.main()
