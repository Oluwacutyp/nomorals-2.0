"""Delivery-of-audit-watch over PR #846 watch receipts.

Proves sealed spec, plan-only/attempt receipts over the
PR #846 audit-watch receipt, dedupe/cooldown suppression,
proof ordering, exact verify refusing rehashed non-ok
forgery, present-or-null totals/severity counts carried
never zero-filled, fixture != live, ack/watch/audit/
delivery != fixed, external_send_claimed=false
fixed_claimed=false gating_authorized=false always,
receipt-only injected sender, secret refusal un-echoed,
CLI plan/verify only with sender_not_injected_named=true
in JSON, census 1187 delegated ceiling None baseline
16/171. PR #728 failures
test_verify_rehashed_forgery_refuses and
test_cli_plan_verify_only_no_send carried named, not
claimed fixed.
"""
from __future__ import annotations
import contextlib, copy, hashlib, io, json, pathlib
import unittest
from nomorals.tools.scp_audit_watch_of_delivery_pr839 import (
    audit_delivery, make_audit_spec, watch_audit)
from nomorals.tools.scp_audit_watch_of_delivery_pr816 import (
    attempt_watch_delivery as attempt839,
    audit_delivery as audit839,
    make_audit_spec as make_spec839,
    watch_audit as watch839)
from nomorals.tools.scp_delivery_of_audit_watch_pr788 import (
    attempt_delivery as attempt816,
    plan_delivery as plan816)
from nomorals.tools.scp_delivery_of_audit_watch_pr846 import (
    HONESTY, attempt_delivery, export_delivery_chain_json,
    import_delivery_chain, import_delivery_spec,
    is_known_delivery_blocker, main, make_delivery_spec,
    plan_delivery, render_delivery_result,
    verify_delivery_chain, verify_delivery_spec,
    watch_digest_payload)
from tests.test_scp_delivery_of_audit_watch_pr788 import (
    RECIP, _spec as _delivery_spec, _watch_receipt)

NOW = 1_800_000_000
SECRET = "api_key=" + "x" * 24


def _watch846(rung_down=False):
    watch788 = _watch_receipt()
    dspec816 = _delivery_spec()
    planned = plan816(dspec816, watch788, "chat", RECIP,
                      now=NOW, chain=None)
    assert planned.ok, planned.blockers
    acked816 = attempt816(
        dspec816, watch788, "chat", RECIP, now=NOW + 1,
        chain=None,
        sender=lambda p: {"status": "acked",
                          "ack_ref": "ack-1"},
        authorized=True)
    assert acked816.ok and acked816.state == "acked"
    spec839 = make_spec839("scp816-audit", ["chat"], [RECIP])
    assert spec839.ok, spec839.blockers
    audit = audit839(spec839.spec, dspec816,
                     [acked816.receipt], now=NOW + 2)
    assert audit.ok, audit.blockers
    watch = watch839(spec839.spec, None, audit.receipt,
                     now=NOW + 3)
    assert watch.ok, watch.blockers
    acked = attempt839(
        spec839.spec, watch.receipt, "chat", RECIP,
        now=NOW + 4, chain=None,
        sender=lambda p: {"status": "acked",
                          "ack_ref": "ack-1"},
        authorized=True)
    assert acked.ok and acked.state == "acked", acked
    spec = make_audit_spec("scp839-audit", ["chat"], [RECIP])
    assert spec.ok, spec.blockers
    if rung_down:
        w = watch_audit(spec.spec, None, None, now=NOW + 6)
        assert w.ok, w.blockers
        return w.receipt
    audit = audit_delivery(spec.spec, spec839.spec,
                           [acked.receipt], now=NOW + 5)
    assert audit.ok, audit.blockers
    w = watch_audit(spec.spec, None, audit.receipt,
                    now=NOW + 6)
    assert w.ok, w.blockers
    return w.receipt


def _spec(**kw):
    r = make_delivery_spec(
        kw.pop("delivery_id", "scp846-delivery"),
        kw.pop("channels", ["chat"]),
        kw.pop("recipient_refs", [RECIP]), **kw)
    assert r.ok, r.blockers
    return r.spec


def _reseal(body, field="receipt_sha256"):
    body = {k: v for k, v in body.items() if k != field}
    body[field] = hashlib.sha256(json.dumps(
        body, sort_keys=True,
        separators=(",", ":")).encode()).hexdigest()
    return body


class DeliveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.watch = _watch846()
        cls.rung = _watch846(rung_down=True)
        cls.spec = _spec()

    def plan(self, **kw):
        return plan_delivery(
            kw.pop("spec", self.spec),
            kw.pop("watch", self.watch), "chat", RECIP,
            now=kw.pop("now", NOW + 100),
            chain=kw.pop("chain", None))

    def attempt(self, sender, **kw):
        return attempt_delivery(
            kw.pop("spec", self.spec),
            kw.pop("watch", self.watch), "chat", RECIP,
            now=kw.pop("now", NOW + 100),
            chain=kw.pop("chain", None), sender=sender,
            authorized=kw.pop("authorized", True))

    def test_plan_only_sender_named_no_send_claim(self):
        r = self.plan()
        self.assertTrue(r.ok, r.blockers)
        self.assertEqual(r.state, "planned")
        self.assertIn("sender_not_injected_named", r.blockers)
        d = r.as_dict()
        self.assertTrue(d["sender_not_injected_named"])
        self.assertFalse(d["sender_called"])
        self.assertFalse(d["external_send_claimed"])
        self.assertFalse(d["fixed_claimed"])
        self.assertFalse(d["gating_authorized"])
        self.assertEqual(r.receipt["proof_level"], "encoded")
        self.assertIsNone(r.receipt["sender_result_sha256"])
        self.assertTrue(r.receipt["recipient_masked"]
                        .endswith("…"))

    def test_payload_summary_only_totals_present_or_null(self):
        payload, blockers = watch_digest_payload(self.watch)
        self.assertEqual(blockers, ())
        self.assertNotIn("snapshot", payload)
        self.assertEqual(payload["watch_receipt_sha256"],
                         self.watch["receipt_sha256"])
        self.assertEqual(payload["audit_id"], "scp839-audit")
        for v in payload["totals"].values():
            self.assertTrue(v is None or v >= 1)
        for v in payload["severity_counts"].values():
            self.assertTrue(v is None or v >= 1)

    def test_rung_down_watch_delivered_named_not_quiet(self):
        r = self.plan(watch=self.rung)
        self.assertTrue(r.ok, r.blockers)
        self.assertTrue(r.receipt["payload"]["rung_down"])
        self.assertEqual(r.receipt["payload"]["outcome"],
                         "rung_down")
        self.assertIsNone(r.receipt["payload"]["totals"])

    def test_duplicate_plan_suppressed_named(self):
        first = self.plan()
        second = self.plan(now=NOW + 101,
                           chain=[first.receipt])
        self.assertEqual(second.state, "suppressed")
        self.assertEqual(second.receipt["disposition"],
                         "duplicate_suppressed")
        v = verify_delivery_chain(
            self.spec, [first.receipt, second.receipt])
        self.assertTrue(v.ok, v.blockers)

    def test_cooldown_suppressed_named(self):
        spec = _spec(cooldown_seconds=3600)
        failed = attempt_delivery(
            spec, self.watch, "chat", RECIP, now=NOW + 100,
            sender=lambda p: {"status": "failed"},
            authorized=True)
        self.assertEqual(failed.state, "nack_failed")
        again = plan_delivery(spec, self.watch, "chat",
                              RECIP, now=NOW + 200,
                              chain=[failed.receipt])
        self.assertEqual(again.state, "suppressed")
        self.assertEqual(again.receipt["disposition"],
                         "cooldown_suppressed")

    def test_acked_attempt_ack_never_fixed(self):
        seen = []
        r = self.attempt(lambda p: seen.append(p) or
                         {"status": "acked",
                          "ack_ref": "ack-9"})
        self.assertEqual(r.state, "acked")
        self.assertEqual(r.receipt["cause"],
                         "ack_is_not_fixed")
        self.assertEqual(r.receipt["proof_level"], "acked")
        self.assertNotIn("snapshot", seen[0]["payload"])
        self.assertFalse(r.as_dict()["fixed_claimed"])
        v = verify_delivery_chain(self.spec, [r.receipt])
        self.assertTrue(v.ok, v.blockers)

    def test_partial_never_acked(self):
        r = self.attempt(lambda p: {"status": "partial"})
        self.assertEqual(r.state, "partial")
        self.assertNotEqual(r.receipt["proof_level"],
                            "acked")
        self.assertIsNone(r.receipt["ack_ref"])

    def test_no_sender_and_strict_authorize_plan_only(self):
        calls = []
        for sender, auth in ((None, True), ("nope", True),
                             (lambda p: calls.append(p),
                              1),
                             (lambda p: calls.append(p),
                              "yes")):
            r = attempt_delivery(
                self.spec, self.watch, "chat", RECIP,
                now=NOW + 100, sender=sender,
                authorized=auth)
            self.assertEqual(r.state, "planned")
            self.assertFalse(r.sender_called)
        self.assertEqual(calls, [])

    def test_fixture_never_live_sender_never_called(self):
        spec = _spec(mode="fixture")
        calls = []
        r = attempt_delivery(
            spec, self.watch, "chat", RECIP, now=NOW + 100,
            sender=lambda p: calls.append(p) or
            {"status": "acked", "ack_ref": "ack-1"},
            authorized=True)
        self.assertEqual(r.state, "planned")
        self.assertEqual(r.receipt["disposition"],
                         "fixture_plan_only")
        self.assertEqual(calls, [])
        forged = _reseal({**r.receipt, "state": "acked",
                          "proof_level": "acked",
                          "ack_ref": "ack-1"})
        v = verify_delivery_chain(spec, [forged])
        self.assertFalse(v.ok)
        self.assertIn("forged_claim_present", v.blockers)

    def test_dead_letter_after_max_attempts(self):
        spec = _spec(max_attempts=1)
        r = attempt_delivery(
            spec, self.watch, "chat", RECIP, now=NOW + 100,
            sender=lambda p: {"status": "failed"},
            authorized=True)
        self.assertEqual(r.state, "dead_letter")
        self.assertIsNone(r.receipt["next_retry_at"])

    def test_sender_exception_and_secret_result_rung_down(self):
        def boom(p):
            raise RuntimeError(SECRET)
        for sender in (boom,
                       lambda p: {"status": "acked",
                                  "note": SECRET}):
            r = self.attempt(sender)
            self.assertEqual(r.state, "nack_failed")
            self.assertEqual(r.receipt["disposition"],
                             "sender_rung_down")
            self.assertNotIn(SECRET, json.dumps(r.as_dict()))

    def test_verify_rehashed_forgery_refuses_non_noop(self):
        r = self.plan()
        forged = copy.deepcopy(r.receipt)
        forged["honesty"] = {**HONESTY,
                             "fixed_claimed": True}
        forged = _reseal(forged)
        v = verify_delivery_chain(self.spec, [forged])
        self.assertFalse(v.ok)
        self.assertIn("forged_claim_present", v.blockers)

    def test_delivery_key_mismatch_refuses_rehashed(self):
        r = self.plan()
        forged = _reseal({**r.receipt,
                          "delivery_key": "0" * 64,
                          "dedupe_key": "0" * 64})
        v = verify_delivery_chain(self.spec, [forged])
        self.assertFalse(v.ok)
        self.assertIn("delivery_key_mismatch", v.blockers)

    def test_duplicate_acked_refuses(self):
        r = self.attempt(lambda p: {"status": "acked",
                                    "ack_ref": "ack-1"})
        second = copy.deepcopy(r.receipt)
        second["sequence"] = 2
        second["prev_receipt_sha256"] = \
            r.receipt["receipt_sha256"]
        second = _reseal(second)
        v = verify_delivery_chain(
            self.spec, [r.receipt, second])
        self.assertFalse(v.ok)
        self.assertIn("duplicate_acked_delivery", v.blockers)

    def test_watch_tamper_and_forged_honesty_refuse(self):
        bad = copy.deepcopy(self.watch)
        bad["outcome"] = "alert"
        payload, blockers = watch_digest_payload(bad)
        self.assertIsNone(payload)
        self.assertIn("watch_hash_mismatch", blockers)
        bad = _reseal({**self.watch, "honesty": {
            **self.watch["honesty"],
            "external_send_claimed": True}})
        payload, blockers = watch_digest_payload(bad)
        self.assertIsNone(payload)
        self.assertIn("watch_honesty_mismatch", blockers)
        bad = _reseal({**self.watch, "events": [
            {"event": "no_change", "severity": "critical",
             "alert": True}]})
        payload, blockers = watch_digest_payload(bad)
        self.assertIsNone(payload)
        self.assertIn("watch_events_invalid", blockers)
        snap = copy.deepcopy(self.watch["snapshot"])
        snap["totals"]["acked"] = 0
        bad = _reseal({**self.watch, "snapshot": snap})
        payload, blockers = watch_digest_payload(bad)
        self.assertIsNone(payload)
        self.assertIn("watch_totals_invalid", blockers)

    def test_spec_caps_refuse_named_never_clamp(self):
        for kw, blocker in (
                ({"max_attempts": 99},
                 "max_attempts_invalid"),
                ({"cooldown_seconds": 10 ** 9},
                 "cooldown_invalid"),
                ({"mode": "prod"}, "mode_unknown"),
                ({"channels": ["carrier-pigeon"]},
                 "channels_invalid")):
            r = make_delivery_spec(
                "scp846-delivery", kw.pop("channels",
                                          ["chat"]),
                [RECIP], **kw)
            self.assertFalse(r.ok)
            self.assertIn(blocker, r.blockers)
            self.assertTrue(
                is_known_delivery_blocker(blocker))
        self.assertEqual(verify_delivery_spec(self.spec), ())

    def test_channel_recipient_allowlist(self):
        r = plan_delivery(self.spec, self.watch, "email",
                          RECIP, now=NOW + 100)
        self.assertFalse(r.ok)
        self.assertIn("channel_not_allowlisted", r.blockers)
        other = hashlib.sha256(b"other").hexdigest()
        r = plan_delivery(self.spec, self.watch, "chat",
                          other, now=NOW + 100)
        self.assertIn("recipient_not_allowlisted",
                      r.blockers)

    def test_secret_input_refused_no_echo(self):
        r = make_delivery_spec(SECRET, ["chat"], [RECIP])
        self.assertFalse(r.ok)
        self.assertIn("secret_like_input_refused",
                      r.blockers)
        self.assertNotIn(SECRET, json.dumps(r.as_dict()))
        r = plan_delivery(self.spec, SECRET, "chat", RECIP,
                          now=NOW + 100)
        self.assertFalse(r.ok)
        self.assertNotIn(SECRET, json.dumps(r.as_dict()))

    def test_import_export_strict(self):
        r = self.plan()
        raw = export_delivery_chain_json([r.receipt])
        v = import_delivery_chain(self.spec, raw)
        self.assertTrue(v.ok, v.blockers)
        dup = '{"a": 1, "a": 2}'
        self.assertIn("import_duplicate_json_keys",
                      import_delivery_spec(dup).blockers)
        spec = import_delivery_spec(json.dumps(self.spec))
        self.assertTrue(spec.ok, spec.blockers)

    def test_cli_plan_verify_only_no_send_json_named(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main([
                "--spec-json", json.dumps(self.spec),
                "--watch-json", json.dumps(self.watch),
                "--channel", "chat",
                "--recipient-ref", RECIP,
                "--now", str(NOW + 100)])
        self.assertEqual(code, 0)
        data = json.loads(out.getvalue())
        self.assertTrue(data["sender_not_injected_named"])
        self.assertFalse(data["external_send_claimed"])
        self.assertFalse(data["fixed_claimed"])
        self.assertFalse(data["gating_authorized"])
        with self.assertRaises(SystemExit):
            with contextlib.redirect_stderr(io.StringIO()):
                main(["--spec-json", "{}", "--send"])

    def test_render_honesty(self):
        text = render_delivery_result(self.plan())
        for needle in ("external_send_claimed=false",
                       "fixed_claimed=false",
                       "gating_authorized=false",
                       "ack/watch never fixed",
                       "fixture never live"):
            self.assertIn(needle, text)

    def test_docs_over_10kb_and_census(self):
        root = pathlib.Path(__file__).resolve().parents[1]
        for name in ("README.md", "docs/SUITE_RUNTIME.md",
                     "ARCHITECTURE.md",
                     "docs/SCP_DELIVERY_OF_AUDIT_WATCH_"
                     "PR846.md"):
            self.assertGreater(
                len((root / name).read_bytes()), 10240, name)
        census = (root / "tests/registry_census.py").read_text()
        self.assertIn("1187", census)


if __name__ == "__main__":
    unittest.main()
