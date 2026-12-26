"""Ceiling-pin delivery successor stacked on PR #201 watch.

Proves injected-sender only, strict authorize, masked/hashed
recipients, dedupe/cooldown, bounded retry/dead-letter,
fixture never live, ack never fixed, recipient-breach and
underlying fixture named in payload, CLI plan/verify,
census 1187 ceiling None docs >10KB.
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

from nomorals.tools.ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch import (
    observe_delivery_audit,
)
from nomorals.tools.ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery import (
    CHANNELS,
    export_delivery_chain_json,
    import_delivery_chain,
    import_delivery_spec,
    is_known_delivery_blocker,
    main,
    make_delivery_spec,
    plan_delivery,
    attempt_delivery,
    render_delivery_result,
    verify_delivery_chain,
    verify_delivery_spec,
    watch_digest_payload,
)
from tests.test_ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch import (
    T,
    _audit_receipt,
    _watch_spec,
)

NOW = T + 10_000
RECIPIENT = "ops-room-7"
RECIPIENT_SHA = hashlib.sha256(RECIPIENT.encode()).hexdigest()
SECRET = "token=supersecretvalue123"


def _watch_receipt():
    result = observe_delivery_audit(
        _watch_spec(), _audit_receipt()[3].receipt,
        observed_at=T)
    assert result.ok, result.blockers
    return result.receipt


def _spec(**kwargs):
    kwargs.setdefault("deliver_outcomes", ("ok", "alert"))
    result = make_delivery_spec("pin-audit", **kwargs)
    assert result.ok, result.blockers
    return result.spec


def _plan(spec=None, receipt=None, **kwargs):
    kwargs.setdefault("recipient_ref", RECIPIENT)
    kwargs.setdefault("now", NOW)
    return plan_delivery(
        spec or _spec(), receipt or _watch_receipt(),
        kwargs.pop("channel", "chat"), **kwargs)


def _reseal(body, field="receipt_sha256"):
    body = {k: v for k, v in body.items() if k != field}
    body[field] = hashlib.sha256(json.dumps(
        body, sort_keys=True,
        separators=(",", ":")).encode()).hexdigest()
    return body


class SpecTests(unittest.TestCase):
    def test_spec_mints_sealed_with_allowlists(self):
        spec = _spec(channels=("email", "chat"),
                     allowed_recipient_ref_sha256s=[
                         RECIPIENT_SHA])
        self.assertEqual(verify_delivery_spec(spec), ())
        self.assertEqual(spec["channels"], ["chat", "email"])
        self.assertEqual(
            spec["allowed_recipient_ref_sha256s"],
            [RECIPIENT_SHA])
        self.assertFalse(spec["honesty"]["built_in_send"])
        self.assertFalse(spec["honesty"]["ack_means_fixed"])
        self.assertTrue(spec["honesty"]["fixture_never_live"])

    def test_spec_refuses_bad_allowlists_and_bounds(self):
        bad = make_delivery_spec(
            "Bad Id!", channels=("smoke-signal",),
            allowed_recipient_ref_sha256s=["nope", "nope"],
            deliver_outcomes=("loud",), cooldown_seconds=-1,
            max_attempts=99, backoff_seconds=(0,))
        self.assertFalse(bad.ok)
        for blocker in (
                "spec_watch_id_malformed",
                "spec_channels_invalid",
                "spec_recipient_allowlist_invalid",
                "spec_outcomes_invalid",
                "spec_cooldown_invalid",
                "spec_max_attempts_invalid",
                "spec_backoff_invalid"):
            self.assertIn(blocker, bad.blockers)
            self.assertTrue(is_known_delivery_blocker(blocker))

    def test_spec_hand_edit_refuses(self):
        spec = _spec()
        spec["channels"] = ["pager"]
        self.assertIn("spec_hash_mismatch",
                      verify_delivery_spec(spec))
        spec = _spec()
        spec["extra"] = 1
        self.assertIn("spec_unknown_field:extra",
                      verify_delivery_spec(spec))


class PayloadTests(unittest.TestCase):
    def test_payload_closed_vocab_only(self):
        payload, blockers = watch_digest_payload(
            _watch_receipt())
        self.assertEqual(blockers, ())
        self.assertEqual(payload["outcome"], "ok")
        self.assertEqual(payload["verdict"], "clean")
        self.assertEqual(payload["ack_rate"], 1.0)
        self.assertEqual(payload["dead_letters"], 0)
        self.assertFalse(payload["fixture_as_live_named"])
        self.assertEqual(
            [e["event"] for e in payload["events"]],
            ["baseline"])
        self.assertNotIn("detail", json.dumps(payload))

    def test_tampered_watch_receipt_refuses(self):
        receipt = _watch_receipt()
        receipt["outcome"] = "alert"
        payload, blockers = watch_digest_payload(receipt)
        self.assertIsNone(payload)
        self.assertEqual(blockers, ("watch_receipt_invalid",))


class PlanTests(unittest.TestCase):
    def test_plan_masked_hashed_recipient_never_echoed(self):
        result = _plan()
        self.assertTrue(result.ok, result.blockers)
        receipt = result.receipts[-1]
        self.assertEqual(receipt["state"], "planned")
        self.assertEqual(receipt["recipient_ref_sha256"],
                         RECIPIENT_SHA)
        self.assertEqual(
            receipt["recipient_masked"],
            f"sha256:{RECIPIENT_SHA[:8]}…"
            f"{RECIPIENT_SHA[-4:]}")
        self.assertNotIn(RECIPIENT, json.dumps(result.as_dict()))
        self.assertNotIn(RECIPIENT,
                         render_delivery_result(result))
        self.assertFalse(result.sender_called)

    def test_channel_and_recipient_allowlists_enforced(self):
        result = _plan(channel="pager")
        self.assertIn("channel_not_allowlisted",
                      result.blockers)
        result = _plan(channel="smoke-signal")
        self.assertIn("channel_unknown", result.blockers)
        spec = _spec(allowed_recipient_ref_sha256s=[
            "0" * 64])
        result = _plan(spec=spec)
        self.assertIn("recipient_not_allowlisted",
                      result.blockers)
        spec = _spec(allowed_recipient_ref_sha256s=[
            RECIPIENT_SHA])
        self.assertTrue(_plan(spec=spec).ok)

    def test_secret_recipient_refused_un_echoed(self):
        result = _plan(recipient_ref=SECRET)
        self.assertIn("secret_like_input_refused",
                      result.blockers)
        self.assertNotIn("supersecretvalue123",
                         json.dumps(result.as_dict()))

    def test_watch_binding_and_outcome_enforced(self):
        spec = _spec(watch_spec_sha256="0" * 64)
        self.assertIn("watch_spec_mismatch",
                      _plan(spec=spec).blockers)
        spec = make_delivery_spec(
            "other-watch",
            deliver_outcomes=("ok", "alert")).spec
        self.assertIn("watch_id_mismatch",
                      _plan(spec=spec).blockers)
        spec = _spec(deliver_outcomes=("alert",))
        self.assertIn("outcome_not_deliverable",
                      _plan(spec=spec).blockers)


class AttemptTests(unittest.TestCase):
    def _planned(self, **kwargs):
        result = _plan(**kwargs)
        assert result.ok, result.blockers
        return result

    def test_strict_authorize_and_injected_sender_only(self):
        planned = self._planned()
        for authorize, blocker in (
                (None, "authorization_required"),
                (False, "authorization_required"),
                ("true", "authorization_not_strict_bool"),
                (1, "authorization_not_strict_bool")):
            result = attempt_delivery(
                _spec(), _watch_receipt(), planned.chain,
                sender=lambda env: {"status": "acked"},
                authorize=authorize, now=NOW + 1)
            self.assertIn(blocker, result.blockers)
            self.assertFalse(result.sender_called)
        result = attempt_delivery(
            _spec(), _watch_receipt(), planned.chain,
            sender=None, authorize=True, now=NOW + 1)
        self.assertIn("sender_not_injected", result.blockers)
        result = attempt_delivery(
            _spec(), _watch_receipt(), planned.chain,
            sender="chat", authorize=True, now=NOW + 1)
        self.assertIn("sender_not_callable", result.blockers)

    def test_ack_is_not_fixed_and_envelope_masked(self):
        seen = {}

        def sender(envelope):
            seen.update(envelope)
            return {"status": "acked", "proof": "received",
                    "ack_ref": "ack-1"}

        planned = self._planned()
        result = attempt_delivery(
            _spec(), _watch_receipt(), planned.chain,
            sender=sender, authorize=True, now=NOW + 1)
        self.assertTrue(result.ok, result.blockers)
        self.assertEqual(result.outcome, "acked")
        final = result.chain[-1]
        self.assertEqual(final["proof_level"], "received")
        self.assertFalse(final["ack_means_fixed"])
        self.assertEqual(final["underlying_outcome"], "ok")
        self.assertEqual(final["disposition"],
                         "acked_not_fixed")
        self.assertEqual(seen["recipient_masked"],
                         final["recipient_masked"])
        self.assertNotIn(RECIPIENT, json.dumps(seen))
        verdict = verify_delivery_chain(
            _spec(), list(result.chain), _watch_receipt())
        self.assertTrue(verdict.ok, verdict.blockers)

    def test_dedupe_acked_and_cooldown_suppress(self):
        planned = self._planned()
        acked = attempt_delivery(
            _spec(), _watch_receipt(), planned.chain,
            sender=lambda env: {"status": "acked"},
            authorize=True, now=NOW + 1)
        again = _plan(now=NOW + 7200,
                      previous_receipts=acked.chain)
        self.assertEqual(again.outcome, "suppressed")
        self.assertEqual(again.receipts[-1]["disposition"],
                         "suppressed_duplicate_acked")
        # cooldown: planned but unacked, repeat inside window
        repeat = _plan(now=NOW + 60,
                       previous_receipts=planned.chain)
        self.assertEqual(repeat.receipts[-1]["disposition"],
                         "suppressed_cooldown")

    def test_bounded_retry_then_dead_letter(self):
        spec = _spec(max_attempts=2, backoff_seconds=(60,))
        planned = _plan(spec=spec)
        calls = []

        def sender(envelope):
            calls.append(envelope["attempt"])
            return {"status": "failed",
                    "error_kind": "sender_timeout",
                    "retryable": True}

        first = attempt_delivery(
            spec, _watch_receipt(), planned.chain,
            sender=sender, authorize=True, now=NOW + 1)
        self.assertEqual(first.outcome, "failed")
        self.assertEqual(first.chain[-1]["next_retry_at"],
                         NOW + 61)
        early = attempt_delivery(
            spec, _watch_receipt(), first.chain,
            sender=sender, authorize=True, now=NOW + 30)
        self.assertIn("retry_not_due", early.blockers)
        second = attempt_delivery(
            spec, _watch_receipt(), first.chain,
            sender=sender, authorize=True, now=NOW + 61)
        self.assertEqual(second.outcome, "dead_letter")
        self.assertEqual(second.chain[-1]["disposition"],
                         "dead_letter_exhausted")
        self.assertEqual(calls, [1, 2])
        verdict = verify_delivery_chain(
            spec, list(second.chain), _watch_receipt())
        self.assertTrue(verdict.ok, verdict.blockers)

    def test_non_retryable_and_sender_exception(self):
        planned = self._planned()
        result = attempt_delivery(
            _spec(), _watch_receipt(), planned.chain,
            sender=lambda env: {
                "status": "failed",
                "error_kind": "recipient_unreachable",
                "retryable": False},
            authorize=True, now=NOW + 1)
        self.assertEqual(result.outcome, "dead_letter")
        self.assertEqual(result.chain[-1]["disposition"],
                         "dead_letter_non_retryable")

        def boom(envelope):
            raise RuntimeError(SECRET)

        planned = self._planned()
        result = attempt_delivery(
            _spec(), _watch_receipt(), planned.chain,
            sender=boom, authorize=True, now=NOW + 1)
        self.assertEqual(result.chain[-1]["error_kind"],
                         "sender_exception")
        self.assertNotIn("supersecretvalue123",
                         json.dumps(result.as_dict()))

    def test_secret_sender_result_never_echoed(self):
        planned = self._planned()
        result = attempt_delivery(
            _spec(), _watch_receipt(), planned.chain,
            sender=lambda env: {"status": "acked",
                                "ack_ref": SECRET},
            authorize=True, now=NOW + 1)
        self.assertEqual(result.chain[-1]["error_kind"],
                         "sender_result_invalid")
        self.assertNotIn("supersecretvalue123",
                         json.dumps(result.as_dict()))

    def test_fixture_never_live_and_does_not_suppress_live(self):
        planned = _plan(mode="fixture")
        result = attempt_delivery(
            _spec(), _watch_receipt(), planned.chain,
            sender=lambda env: {"status": "acked",
                                "proof": "received",
                                "ack_ref": "fx-1"},
            authorize=True, now=NOW + 1)
        final = result.chain[-1]
        self.assertTrue(final["fixture"])
        self.assertFalse(final["live"])
        self.assertEqual(final["proof_level"], "handed_off")
        self.assertEqual(final["disposition"],
                         "fixture_acked_never_live")
        live = _plan(now=NOW + 7200,
                     previous_receipts=result.chain)
        self.assertTrue(live.ok, live.blockers)
        self.assertEqual(live.outcome, "planned")


class VerifyTests(unittest.TestCase):
    def _acked_chain(self):
        planned = _plan()
        result = attempt_delivery(
            _spec(), _watch_receipt(), planned.chain,
            sender=lambda env: {"status": "acked"},
            authorize=True, now=NOW + 1)
        return list(result.chain)

    def test_verify_rederives_and_forgery_refuses(self):
        chain = self._acked_chain()
        self.assertTrue(verify_delivery_chain(
            _spec(), chain, _watch_receipt()).ok)
        forged = copy.deepcopy(chain)
        forged[-1]["recipient_masked"] = "sha256:deadbeef…0000"
        forged[-1] = _reseal(forged[-1])
        verdict = verify_delivery_chain(_spec(), forged)
        self.assertFalse(verdict.ok)
        forged = copy.deepcopy(chain)
        forged[-1]["ack_means_fixed"] = True
        forged[-1] = _reseal(forged[-1])
        self.assertIn(
            "chain_ack_claimed_fixed",
            verify_delivery_chain(_spec(), forged).blockers)
        forged = copy.deepcopy(chain)
        forged[1]["prev_receipt_sha256"] = "0" * 64
        forged[1] = _reseal(forged[1])
        self.assertIn(
            "chain_broken_linkage",
            verify_delivery_chain(_spec(), forged).blockers)

    def test_import_export_roundtrip_strict(self):
        chain = self._acked_chain()
        payload = export_delivery_chain_json(chain)
        imported = import_delivery_chain(_spec(), payload)
        self.assertTrue(imported.ok, imported.blockers)
        self.assertEqual(len(imported.chain), len(chain))
        dup = '{"a": 1, "a": 2}'
        self.assertIn("import_duplicate_json_keys",
                      import_delivery_spec(dup).blockers)
        spec_payload = json.dumps(_spec())
        self.assertTrue(
            import_delivery_spec(spec_payload).ok)


class CliAndDocsTests(unittest.TestCase):
    def _write(self, directory, name, payload):
        path = os.path.join(directory, name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(payload if isinstance(payload, str)
                     else json.dumps(payload))
        return path

    def test_cli_plan_and_verify_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            spec_path = self._write(tmp, "spec.json", _spec())
            watch_path = self._write(
                tmp, "watch.json", _watch_receipt())
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main([
                    "--spec-json", spec_path,
                    "--watch-receipt-json", watch_path,
                    "--channel", "chat",
                    "--recipient-ref-sha256", RECIPIENT_SHA,
                    "--now", str(NOW), "--json"])
            self.assertEqual(code, 0, out.getvalue())
            planned = json.loads(out.getvalue())
            chain_path = self._write(
                tmp, "chain.json", planned["chain"])
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = main([
                    "--spec-json", spec_path,
                    "--verify-chain-json", chain_path])
            self.assertEqual(code, 0, out.getvalue())
            self.assertIn("verify_ok=true", out.getvalue())
            for flag in ("--send", "--make-spec", "--apply",
                         "--write", "--out"):
                with contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit):
                        main(["--spec-json", spec_path, flag])

    def test_docs_over_10kb_and_census_unchanged(self):
        root = os.path.dirname(os.path.dirname(
            os.path.abspath(__file__)))
        doc = os.path.join(
            root, "docs",
            "CEILING_PIN_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_"
            "DELIVERY.md")
        self.assertGreater(os.path.getsize(doc), 10_240)
        with open(os.path.join(
                root, "tests", "registry_census.py"),
                encoding="utf-8") as fh:
            census = fh.read()
        self.assertIn("TOOL_CENSUS = 1187", census)
        self.assertIn('"undeclared_delegated": None', census)
        self.assertEqual(
            CHANNELS,
            ("chat", "email", "webhook", "sms", "pager"))


class PayloadNamedTests(unittest.TestCase):
    def test_payload_names_breach_and_fixture_fields(self):
        payload, blockers = watch_digest_payload(
            _watch_receipt())
        self.assertEqual(blockers, ())
        for field in ("recipient_breach_named",
                      "underlying_fixture_as_live_named",
                      "underlying_fixture_as_live_count_named",
                      "payload_dead_letters_named"):
            self.assertIn(field, payload)
        self.assertFalse(payload["recipient_breach_named"])

    def test_render_names_payload_fields(self):
        result = _plan()
        self.assertTrue(result.ok, result.blockers)
        text = render_delivery_result(result)
        self.assertIn("recipient_breach_named=", text)
        self.assertIn("ack_means_fixed=false", text)


if __name__ == "__main__":
    unittest.main()
