"""Schema ceiling-pin audit-watch delivery successor
(stacked on PR #709).

Proves injected-sender delivery + verify over PR #709
audit-watch receipts: sealed spec caps refuse named,
strict-bool authorize, injected sender only, dedupe /
cooldown suppression visible, bounded retry and
dead-letter, hash verify re-deriving, secret refusal
un-echoed, int-or-null deltas named never zero-filled
(including count-total-delta-delta-delta-delta naming
bounded by receipts), fixture never live, ack/watch/
audit never fixed, CLI plan/verify only, receipt-only
no external send claimed by the organ, census 1187
ceiling None baseline 16/171.
"""
from __future__ import annotations
import contextlib, copy, hashlib, io, json, pathlib
import tempfile, unittest
from nomorals.tools.scp_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch import (
    observe_delivery_audit)
from nomorals.tools.scp_aw_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery import (
    attempt_delivery, export_delivery_chain_json,
    import_delivery_chain, import_delivery_spec,
    is_known_delivery_blocker, main, make_delivery_spec,
    plan_delivery, render_delivery_result,
    verify_delivery_chain, verify_delivery_spec,
    watch_digest_payload)
from tests.test_scp_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch import _audit, _forged_audit, _spec
from tests.test_ceiling_pin_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch import NOW

RECIPIENT = "ops-room-709"
RECIPIENT_SHA = hashlib.sha256(RECIPIENT.encode()).hexdigest()
SECRET = "api_key=sk-709secretvalue123456"
NEW_COUNT = "count_total_delta_delta_delta_delta_named"
NEW_DELTA = NEW_COUNT + "_delta_named"
DELTA_FIELDS = (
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
    "count_total_delta_delta_named_delta_named",
    "count_total_delta_delta_delta_named_delta_named",
    NEW_DELTA)


def _reseal(body, field):
    body = {k: v for k, v in body.items() if k != field}
    body[field] = hashlib.sha256(json.dumps(
        body, sort_keys=True,
        separators=(",", ":")).encode()).hexdigest()
    return body


def _watch(audit=None, previous=None, at=NOW + 30):
    if audit is None:
        _s, _w, _c, audit = _audit()
    r = observe_delivery_audit(
        _spec(), audit, previous_receipt=previous,
        observed_at=at)
    assert r.ok, r.blockers
    return r.receipt


def _dspec(watch=None, **kw):
    kw.setdefault("deliver_outcomes", ("ok", "alert"))
    kw.setdefault(
        "recipient_allowlist_sha256", (RECIPIENT_SHA,))
    r = make_delivery_spec(
        "scp685-watch",
        watch["spec_sha256"] if watch else None, **kw)
    assert r.ok, r.blockers
    return r.spec


def _planned(watch=None, spec=None, now=NOW + 40,
             previous=(), mode="live"):
    watch = watch or _watch()
    spec = spec or _dspec(watch)
    r = plan_delivery(
        spec, watch, "chat", recipient_ref=RECIPIENT,
        now=now, previous_receipts=list(previous),
        mode=mode)
    assert r.ok, r.blockers
    return spec, watch, r


def _ack_sender(calls):
    def sender(env):
        calls.append(env)
        return {"status": "acked", "proof": "received",
                "ack_ref": "ack-709"}
    return sender


class PayloadDeltaTests(unittest.TestCase):
    def test_baseline_deltas_null_never_zero_filled(self):
        watch = _watch()
        payload, blockers = watch_digest_payload(watch)
        self.assertEqual(blockers, ())
        for field in DELTA_FIELDS:
            self.assertIn(field, payload)
            self.assertIsNone(payload[field], field)
        self.assertIn(NEW_COUNT, payload["counts"])
        self.assertLessEqual(
            payload["counts"][NEW_COUNT],
            payload["counts"]["receipts"])

    def test_second_poll_deltas_int_named(self):
        first = _watch()
        second = _watch(previous=first, at=NOW + 31)
        payload, blockers = watch_digest_payload(second)
        self.assertEqual(blockers, ())
        for field in DELTA_FIELDS:
            self.assertIsInstance(payload[field], int, field)
            self.assertNotIsInstance(
                payload[field], bool, field)
        self.assertEqual(payload[NEW_DELTA], 0)

    def test_rung_down_counts_and_deltas_null(self):
        r = observe_delivery_audit(
            _spec(), {}, observed_at=NOW + 30)
        self.assertTrue(r.ok, r.blockers)
        self.assertTrue(r.receipt["rung_down"])
        payload, blockers = watch_digest_payload(r.receipt)
        self.assertEqual(blockers, ())
        self.assertIsNone(payload["counts"])
        self.assertIsNone(payload["dead_letters"])
        self.assertIsNone(payload["ack_rate"])
        for field in DELTA_FIELDS:
            self.assertIsNone(payload[field], field)

    def test_zero_filled_rung_down_delta_refuses(self):
        r = observe_delivery_audit(
            _spec(), {}, observed_at=NOW + 30)
        spec, watch, planned = _planned(watch=r.receipt)
        chain = copy.deepcopy(list(planned.chain))
        chain[-1]["payload"][NEW_DELTA] = 0
        chain[-1]["payload_sha256"] = hashlib.sha256(
            json.dumps(chain[-1]["payload"], sort_keys=True,
                       separators=(",", ":")).encode()
        ).hexdigest()
        chain[-1] = _reseal(chain[-1], "receipt_sha256")
        verdict = verify_delivery_chain(spec, chain)
        self.assertFalse(verdict.ok)
        self.assertIn("chain_payload_invalid",
                      verdict.blockers)

    def test_inflated_new_count_level_refuses(self):
        watch = _watch()
        bad = copy.deepcopy(watch)
        counts = bad["snapshot"]["counts"]
        counts[NEW_COUNT] = counts["receipts"] + 1
        bad = _reseal(bad, "receipt_sha256")
        payload, blockers = watch_digest_payload(bad)
        self.assertIsNone(payload)
        self.assertIn("watch_receipt_invalid", blockers)
        spec = _dspec(watch)
        planned = plan_delivery(
            spec, bad, "chat", recipient_ref=RECIPIENT,
            now=NOW + 40)
        self.assertFalse(planned.ok)
        self.assertFalse(planned.sender_called)

    def test_tampered_watch_refuses_before_sender(self):
        watch = _watch()
        bad = copy.deepcopy(watch)
        bad["outcome"] = "alert"
        spec, _w, planned = _planned(watch=watch)
        calls = []
        r = attempt_delivery(
            spec, bad, list(planned.chain),
            sender=_ack_sender(calls), authorize=True,
            now=NOW + 41)
        self.assertFalse(r.ok)
        self.assertEqual(calls, [])
        self.assertFalse(r.sender_called)


class SpecAndPlanTests(unittest.TestCase):
    def test_spec_caps_refuse_named_never_clamp(self):
        for kw, blocker in (
                ({"max_attempts": 6},
                 "spec_max_attempts_invalid"),
                ({"cooldown_seconds": 604801},
                 "spec_cooldown_invalid"),
                ({"backoff_seconds": (86401, 1, 1)},
                 "spec_backoff_invalid"),
                ({"channels": ("carrier-pigeon",)},
                 "spec_channels_invalid"),
                ({"deliver_outcomes": ("fixed",)},
                 "spec_outcomes_invalid")):
            r = make_delivery_spec("scp685-watch", **kw)
            self.assertFalse(r.ok, kw)
            self.assertIn(blocker, r.blockers)
            self.assertTrue(
                is_known_delivery_blocker(blocker))

    def test_spec_hand_edit_refuses(self):
        spec = _dspec()
        bad = copy.deepcopy(spec)
        bad["cooldown_seconds"] = 0
        self.assertIn("spec_hash_mismatch",
                      verify_delivery_spec(bad))

    def test_plan_masked_recipient_receipt_only(self):
        spec, watch, planned = _planned()
        receipt = planned.chain[-1]
        self.assertEqual(receipt["state"], "planned")
        self.assertEqual(
            receipt["recipient_ref_sha256"], RECIPIENT_SHA)
        self.assertNotIn(RECIPIENT, json.dumps(planned.as_dict()))
        self.assertFalse(receipt["ack_means_fixed"])
        self.assertFalse(planned.sender_called)
        honesty = receipt["honesty"]
        self.assertTrue(honesty[
            "count_total_delta_delta_delta_delta_named_"
            "bounded_by_receipts"])
        self.assertTrue(honesty[
            "count_total_delta_delta_delta_delta_deltas_"
            "null_unknown_never_zero_filled"])
        self.assertFalse(honesty["built_in_send"])
        self.assertIn("ack_means_fixed=false",
                      render_delivery_result(planned))

    def test_channel_and_recipient_allowlists(self):
        watch = _watch()
        spec = _dspec(watch)
        r = plan_delivery(
            spec, watch, "email", recipient_ref=RECIPIENT,
            now=NOW + 40)
        self.assertIn("channel_not_allowlisted", r.blockers)
        r = plan_delivery(
            spec, watch, "chat", recipient_ref="other-room",
            now=NOW + 40)
        self.assertIn("recipient_not_allowlisted",
                      r.blockers)

    def test_outcome_not_deliverable(self):
        watch = _watch()
        spec = _dspec(watch, deliver_outcomes=("alert",))
        r = plan_delivery(
            spec, watch, "chat", recipient_ref=RECIPIENT,
            now=NOW + 40)
        self.assertFalse(r.ok)
        self.assertIn("outcome_not_deliverable", r.blockers)

    def test_secret_refused_no_echo(self):
        watch = _watch()
        spec = _dspec(watch)
        r = plan_delivery(
            spec, watch, "chat", recipient_ref=SECRET,
            now=NOW + 40)
        self.assertFalse(r.ok)
        self.assertNotIn(SECRET, json.dumps(r.as_dict()))
        self.assertNotIn(SECRET, render_delivery_result(r))


class AttemptTests(unittest.TestCase):
    def test_ack_via_injected_sender_never_fixed(self):
        spec, watch, planned = _planned()
        calls = []
        r = attempt_delivery(
            spec, watch, list(planned.chain),
            sender=_ack_sender(calls), authorize=True,
            now=NOW + 41)
        self.assertTrue(r.ok, r.blockers)
        self.assertEqual(r.outcome, "acked")
        self.assertTrue(r.sender_called)
        self.assertEqual(len(calls), 1)
        self.assertNotIn(RECIPIENT, json.dumps(calls[0]))
        latest = r.chain[-1]
        self.assertEqual(latest["disposition"],
                         "acked_not_fixed")
        self.assertFalse(latest["ack_means_fixed"])
        self.assertEqual(latest["proof_level"], "received")
        verdict = verify_delivery_chain(
            spec, list(r.chain), watch)
        self.assertTrue(verdict.ok, verdict.blockers)

    def test_strict_bool_authorize_only(self):
        spec, watch, planned = _planned()
        for authorize in (1, "yes", None, False):
            calls = []
            r = attempt_delivery(
                spec, watch, list(planned.chain),
                sender=_ack_sender(calls),
                authorize=authorize, now=NOW + 41)
            self.assertFalse(r.ok, authorize)
            self.assertEqual(calls, [])
            self.assertTrue(any(
                b.startswith("authorization_")
                for b in r.blockers), r.blockers)

    def test_sender_must_be_injected_callable(self):
        spec, watch, planned = _planned()
        r = attempt_delivery(
            spec, watch, list(planned.chain), sender=None,
            authorize=True, now=NOW + 41)
        self.assertIn("sender_not_injected", r.blockers)
        r = attempt_delivery(
            spec, watch, list(planned.chain),
            sender="chat-client", authorize=True,
            now=NOW + 41)
        self.assertIn("sender_not_callable", r.blockers)

    def test_dedupe_acked_and_cooldown_suppressed(self):
        spec, watch, planned = _planned()
        done = attempt_delivery(
            spec, watch, list(planned.chain),
            sender=_ack_sender([]), authorize=True,
            now=NOW + 41)
        again = plan_delivery(
            spec, watch, "chat", recipient_ref=RECIPIENT,
            now=NOW + 42, previous_receipts=list(done.chain))
        self.assertFalse(again.ok)
        self.assertEqual(again.chain[-1]["state"],
                         "suppressed")
        self.assertEqual(
            again.chain[-1]["disposition"],
            "suppressed_duplicate_acked")
        spec2, watch2, planned2 = _planned()
        cool = plan_delivery(
            spec2, watch2, "chat", recipient_ref=RECIPIENT,
            now=NOW + 50,
            previous_receipts=list(planned2.chain))
        self.assertEqual(cool.chain[-1]["disposition"],
                         "suppressed_cooldown")

    def test_partial_never_acked_retry_then_ack(self):
        spec, watch, planned = _planned()
        r = attempt_delivery(
            spec, watch, list(planned.chain),
            sender=lambda env: {
                "status": "partial", "proof": "received",
                "ack_ref": "part-1", "retryable": True},
            authorize=True, now=NOW + 41)
        self.assertEqual(r.outcome, "partial")
        self.assertEqual(r.chain[-1]["state"], "partial")
        early = attempt_delivery(
            spec, watch, list(r.chain),
            sender=_ack_sender([]), authorize=True,
            now=NOW + 42)
        self.assertIn("retry_not_due", early.blockers)
        done = attempt_delivery(
            spec, watch, list(r.chain),
            sender=_ack_sender([]), authorize=True,
            now=r.chain[-1]["next_retry_at"])
        self.assertEqual(done.outcome, "acked")

    def test_failed_retry_and_dead_letter_exhausted(self):
        watch = _watch()
        spec = _dspec(watch, max_attempts=2,
                      backoff_seconds=(60,))
        _s, _w, planned = _planned(watch=watch, spec=spec)
        fail = lambda env: {  # noqa: E731
            "status": "failed",
            "error_kind": "channel_unavailable",
            "retryable": True}
        r = attempt_delivery(
            spec, watch, list(planned.chain), sender=fail,
            authorize=True, now=NOW + 41)
        self.assertEqual(r.outcome, "failed")
        self.assertEqual(r.chain[-1]["next_retry_at"],
                         NOW + 101)
        dead = attempt_delivery(
            spec, watch, list(r.chain), sender=fail,
            authorize=True, now=NOW + 101)
        self.assertEqual(dead.outcome, "dead_letter")
        self.assertEqual(dead.chain[-1]["disposition"],
                         "dead_letter_exhausted")
        verdict = verify_delivery_chain(
            spec, list(dead.chain), watch)
        self.assertTrue(verdict.ok, verdict.blockers)

    def test_non_retryable_and_sender_exception(self):
        spec, watch, planned = _planned()
        r = attempt_delivery(
            spec, watch, list(planned.chain),
            sender=lambda env: {
                "status": "failed",
                "error_kind": "recipient_unreachable",
                "retryable": False},
            authorize=True, now=NOW + 41)
        self.assertEqual(r.chain[-1]["disposition"],
                         "dead_letter_non_retryable")
        spec, watch, planned = _planned()
        def boom(env):
            raise RuntimeError(SECRET)
        r = attempt_delivery(
            spec, watch, list(planned.chain), sender=boom,
            authorize=True, now=NOW + 41)
        self.assertEqual(r.outcome, "failed")
        self.assertEqual(r.chain[-1]["error_kind"],
                         "sender_exception")
        self.assertNotIn(SECRET, json.dumps(r.as_dict()))

    def test_secret_sender_result_no_echo(self):
        spec, watch, planned = _planned()
        r = attempt_delivery(
            spec, watch, list(planned.chain),
            sender=lambda env: {
                "status": "acked", "proof": "received",
                "ack_ref": SECRET},
            authorize=True, now=NOW + 41)
        self.assertEqual(r.chain[-1]["error_kind"],
                         "sender_result_invalid")
        self.assertNotIn(SECRET, json.dumps(r.as_dict()))

    def test_fixture_never_live_never_suppresses_live(self):
        spec, watch, planned = _planned(mode="fixture")
        r = attempt_delivery(
            spec, watch, list(planned.chain),
            sender=lambda env: {
                "status": "acked", "proof": "acked",
                "ack_ref": "fx-1"},
            authorize=True, now=NOW + 41)
        self.assertEqual(r.outcome, "acked")
        latest = r.chain[-1]
        self.assertTrue(latest["fixture"])
        self.assertFalse(latest["live"])
        self.assertEqual(latest["proof_level"], "handed_off")
        self.assertEqual(latest["disposition"],
                         "fixture_acked_never_live")
        live = plan_delivery(
            spec, watch, "chat", recipient_ref=RECIPIENT,
            now=NOW + 5000, previous_receipts=list(r.chain),
            mode="live")
        self.assertTrue(live.ok, live.blockers)
        self.assertEqual(live.chain[-1]["state"], "planned")

    def test_fixture_as_live_ack_never_clears(self):
        watch = _watch(audit=_forged_audit("fixture_as_live"))
        self.assertEqual(watch["outcome"], "alert")
        spec, _w, planned = _planned(watch=watch)
        payload = planned.chain[-1]["payload"]
        self.assertTrue(payload["fixture_as_live_named"])
        done = attempt_delivery(
            spec, watch, list(planned.chain),
            sender=_ack_sender([]), authorize=True,
            now=NOW + 41)
        self.assertEqual(done.outcome, "acked")
        self.assertTrue(done.chain[-1]["payload"][
            "fixture_as_live_named"])
        self.assertEqual(
            done.chain[-1]["underlying_outcome"], "alert")
        self.assertFalse(done.chain[-1]["ack_means_fixed"])


class VerifyImportCliTests(unittest.TestCase):
    def test_verify_rehashed_forgery_refuses(self):
        spec, watch, planned = _planned()
        done = attempt_delivery(
            spec, watch, list(planned.chain),
            sender=_ack_sender([]), authorize=True,
            now=NOW + 41)
        chain = copy.deepcopy(list(done.chain))
        chain[-1]["payload"]["outcome"] = "ok"
        chain[-1]["payload_sha256"] = hashlib.sha256(
            json.dumps(chain[-1]["payload"], sort_keys=True,
                       separators=(",", ":")).encode()
        ).hexdigest()
        chain[-1] = _reseal(chain[-1], "receipt_sha256")
        verdict = verify_delivery_chain(spec, chain, watch)
        self.assertFalse(verdict.ok)
        self.assertTrue(verdict.blockers)

    def test_import_export_strict(self):
        spec, watch, planned = _planned()
        text = export_delivery_chain_json(
            list(planned.chain))
        self.assertIsNotNone(text)
        back = import_delivery_chain(spec, text)
        self.assertTrue(back.ok, back.blockers)
        self.assertEqual(list(back.chain),
                         list(planned.chain))
        dup = import_delivery_chain(
            spec, '[{"a": 1, "a": 2}]')
        self.assertFalse(dup.ok)
        sback = import_delivery_spec(json.dumps(spec))
        self.assertTrue(sback.ok, sback.blockers)

    def test_cli_plan_verify_only_no_send(self):
        watch = _watch()
        spec = _dspec(watch)
        with tempfile.TemporaryDirectory() as td:
            td = pathlib.Path(td)
            (td / "spec.json").write_text(json.dumps(spec))
            (td / "watch.json").write_text(json.dumps(watch))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = main([
                    "--spec-json", str(td / "spec.json"),
                    "--watch-receipt-json",
                    str(td / "watch.json"),
                    "--channel", "chat",
                    "--recipient-ref-sha256", RECIPIENT_SHA,
                    "--now", str(NOW + 40), "--json"])
            self.assertEqual(rc, 0, out.getvalue())
            self.assertIn("sender_not_injected_named=true",
                          out.getvalue())
            body = out.getvalue().splitlines()[-1]
            chain = json.loads(body)["chain"]
            (td / "chain.json").write_text(json.dumps(chain))
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = main([
                    "--spec-json", str(td / "spec.json"),
                    "--verify-chain-json",
                    str(td / "chain.json")])
            self.assertEqual(rc, 0, out.getvalue())
            self.assertIn("verify_ok=true", out.getvalue())
            for flag in ("--send", "--apply", "--write"):
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    with self.assertRaises(SystemExit):
                        main(["--spec-json",
                              str(td / "spec.json"), flag])

    def test_docs_over_10kb_census_unchanged(self):
        root = pathlib.Path(__file__).resolve().parents[1]
        for rel in ("README.md", "docs/SUITE_RUNTIME.md",
                    "ARCHITECTURE.md", "docs/SCP_AW_DELIVERY_AW_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY.md"):
            data = (root / rel).read_bytes()
            self.assertGreater(len(data), 10240, rel)
        census = (root / "tests/registry_census.py").read_text()
        self.assertIn("SCHEMA_DELEGATED_BASELINE_TOOLS = 16",
                      census)
        self.assertIn("SCHEMA_DELEGATED_BASELINE_PARAMS = 171",
                      census)
        self.assertIn('"undeclared_delegated": None', census)
        doc = (root / "docs/SCP_AW_DELIVERY_AW_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_AUDIT_WATCH_DELIVERY_AUDIT_WATCH_DELIVERY.md").read_text()
        self.assertIn("1187", doc)
        self.assertIn("16/171", doc)
        self.assertIn("PR #709", doc)


if __name__ == "__main__":
    unittest.main()
