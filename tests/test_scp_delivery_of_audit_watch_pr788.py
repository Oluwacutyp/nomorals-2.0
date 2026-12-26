"""Delivery-of-audit-watch over PR #788 watch receipts.

Proves sealed spec, plan-only/attempt receipts, dedupe
and cooldown suppression, proof ordering, exact verify
refusing rehashed non-ok forgery, present-or-null totals
and int-or-null deltas carried never zero-filled,
fixture != live, ack/watch != fixed,
external_send_claimed=false fixed_claimed=false
gating_authorized=false always, secret refusal
un-echoed, CLI plan/verify only with
sender_not_injected_named=true in JSON, census 1187
delegated ceiling None baseline 16/171. PR #728
failures test_verify_rehashed_forgery_refuses and
test_cli_plan_verify_only_no_send carried named, not
claimed fixed.
"""
from __future__ import annotations
import contextlib, copy, hashlib, io, json, pathlib
import unittest
from nomorals.tools.scp_aw_delivery_aw_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_aw_delivery_audit_delivery import (
    attempt_delivery as attempt770, plan_delivery as plan770)
from nomorals.tools.scp_aw_delivery_aw_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_aw_delivery_audit_delivery_audit import (
    audit_delivery_chain, make_audit_watch_spec,
    observe_delivery_audit)
from nomorals.tools.scp_delivery_of_audit_watch_pr788 import (
    HONESTY, attempt_delivery, export_delivery_chain_json,
    import_delivery_chain, import_delivery_spec,
    is_known_delivery_blocker, main, make_delivery_spec,
    plan_delivery, render_delivery_result,
    verify_delivery_chain, verify_delivery_spec,
    watch_digest_payload)
from tests.test_scp_aw_delivery_aw_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_aw_delivery_audit_delivery import (
    NOW, RECIPIENT, _ack_sender, _planned)

RECIP = hashlib.sha256(b"recipient-one").hexdigest()
SECRET = "api_key=" + "x" * 24


def _watch_receipt(rung_down=False):
    spec, watch, planned = _planned()
    done = attempt770(spec, watch, list(planned.chain),
                      sender=_ack_sender([]), authorize=True,
                      now=NOW + 61)
    assert done.ok, done.blockers
    audit = audit_delivery_chain(
        spec, list(done.chain), watch_receipt=watch,
        now=NOW + 62)
    assert audit.ok, audit.blockers
    wspec = make_audit_watch_spec(
        "scp788-audit-watch", ack_rate_floor=0,
        dead_letter_threshold=0)
    assert wspec.ok, wspec.blockers
    observed = observe_delivery_audit(
        wspec.spec, None if rung_down else audit.audit,
        observed_at=NOW + 63)
    assert observed.ok, observed.blockers
    return observed.receipt


def _spec(**kw):
    r = make_delivery_spec(
        kw.pop("delivery_id", "scp788-delivery"),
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
        cls.watch = _watch_receipt()
        cls.rung = _watch_receipt(rung_down=True)
        cls.spec = _spec()

    def plan(self, **kw):
        return plan_delivery(
            kw.pop("spec", self.spec),
            kw.pop("watch", self.watch), "chat", RECIP,
            now=kw.pop("now", NOW + 100),
            chain=kw.pop("chain", None))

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

    def test_payload_summary_only_totals_present_or_null(self):
        payload, blockers = watch_digest_payload(self.watch)
        self.assertEqual(blockers, ())
        self.assertNotIn("snapshot", payload)
        self.assertEqual(payload["watch_receipt_sha256"],
                         self.watch["receipt_sha256"])
        for v in payload["totals"].values():
            self.assertTrue(v is None or isinstance(v, int))
        for v in payload["below_threshold"].values():
            self.assertTrue(v is None or isinstance(v, bool)
                            or isinstance(v, int))

    def test_rung_down_watch_delivered_named_not_quiet(self):
        r = self.plan(watch=self.rung)
        self.assertTrue(r.ok, r.blockers)
        self.assertTrue(r.receipt["payload"]["rung_down"])
        self.assertIn("audit_rung_down",
                      [e["event"] for e in
                       r.receipt["payload"]["events"]])
        self.assertIsNone(r.receipt["payload"]["totals"])

    def test_duplicate_plan_suppressed_named(self):
        first = self.plan()
        second = self.plan(chain=[first.receipt],
                           now=NOW + 101)
        self.assertEqual(second.state, "suppressed")
        self.assertEqual(second.receipt["disposition"],
                         "duplicate_suppressed")
        v = verify_delivery_chain(
            self.spec, [first.receipt, second.receipt])
        self.assertTrue(v.ok, v.blockers)
        self.assertEqual(v.counts["plan_only_receipts"], 2)
        self.assertEqual(v.counts["sent_receipts"], 0)

    def test_cooldown_suppressed_named(self):
        spec = _spec(cooldown_seconds=3600)
        failed = attempt_delivery(
            spec, self.watch, "chat", RECIP, now=NOW + 100,
            sender=lambda env: {"status": "failed"},
            authorized=True)
        self.assertEqual(failed.state, "nack_failed")
        again = plan_delivery(spec, self.watch, "chat", RECIP,
                              now=NOW + 200,
                              chain=[failed.receipt])
        self.assertEqual(again.state, "suppressed")
        self.assertEqual(again.receipt["disposition"],
                         "cooldown_suppressed")

    def test_acked_attempt_ack_never_fixed(self):
        calls = []
        def sender(env):
            calls.append(env)
            return {"status": "acked", "ack_ref": "ack-1"}
        r = attempt_delivery(
            self.spec, self.watch, "chat", RECIP,
            now=NOW + 100, sender=sender, authorized=True)
        self.assertEqual(r.state, "acked")
        self.assertTrue(r.sender_called)
        self.assertEqual(r.receipt["proof_level"], "acked")
        self.assertEqual(r.receipt["cause"], "ack_is_not_fixed")
        self.assertFalse(r.as_dict()["fixed_claimed"])
        self.assertNotIn("snapshot", calls[0]["payload"])
        v = verify_delivery_chain(self.spec, [r.receipt])
        self.assertTrue(v.ok, v.blockers)
        self.assertEqual(v.counts["sent_receipts"], 1)

    def test_partial_never_acked(self):
        r = attempt_delivery(
            self.spec, self.watch, "chat", RECIP,
            now=NOW + 100,
            sender=lambda env: {"status": "partial"},
            authorized=True)
        self.assertEqual(r.state, "partial")
        self.assertEqual(r.receipt["proof_level"], "received")
        self.assertIsNone(r.receipt["ack_ref"])

    def test_no_sender_and_strict_authorize_plan_only(self):
        for kw in ({}, {"sender": lambda e: {"status": "acked",
                                             "ack_ref": "a"},
                        "authorized": 1},
                   {"sender": "nope", "authorized": True}):
            r = attempt_delivery(self.spec, self.watch, "chat",
                                 RECIP, now=NOW + 100, **kw)
            self.assertEqual(r.state, "planned")
            self.assertFalse(r.sender_called)

    def test_fixture_never_live_sender_never_called(self):
        spec = _spec(mode="fixture")
        calls = []
        r = attempt_delivery(
            spec, self.watch, "chat", RECIP, now=NOW + 100,
            sender=lambda e: calls.append(e) or
            {"status": "acked", "ack_ref": "a"},
            authorized=True)
        self.assertEqual(r.state, "planned")
        self.assertEqual(calls, [])
        self.assertIn("fixture_sender_never_called", r.blockers)
        forged = copy.deepcopy(r.receipt)
        forged["state"] = "acked"
        forged["proof_level"] = "acked"
        forged["ack_ref"] = "a"
        v = verify_delivery_chain(spec, [_reseal(forged)])
        self.assertFalse(v.ok)
        self.assertIn("forged_claim_present", v.blockers)

    def test_dead_letter_after_max_attempts(self):
        spec = _spec(max_attempts=1)
        r = attempt_delivery(
            spec, self.watch, "chat", RECIP, now=NOW + 100,
            sender=lambda e: {"status": "nacked"},
            authorized=True)
        self.assertEqual(r.state, "dead_letter")
        self.assertIsNone(r.receipt["next_retry_at"])

    def test_sender_exception_and_secret_result_rung_down(self):
        def boom(env):
            raise RuntimeError(SECRET)
        for sender in (boom,
                       lambda e: {"status": "acked",
                                  "note": SECRET}):
            r = attempt_delivery(
                self.spec, self.watch, "chat", RECIP,
                now=NOW + 100, sender=sender, authorized=True)
            self.assertEqual(r.state, "nack_failed")
            self.assertNotIn(SECRET, json.dumps(r.as_dict()))

    def test_verify_rehashed_forgery_refuses_non_noop(self):
        r = self.plan()
        forged = copy.deepcopy(r.receipt)
        forged["state"] = "acked"
        forged["proof_level"] = "acked"
        forged["ack_ref"] = "forged-ack"
        forged["honesty"] = dict(HONESTY, fixed_claimed=True)
        v = verify_delivery_chain(self.spec, [_reseal(forged)])
        self.assertFalse(v.ok)
        self.assertIn("forged_claim_present", v.blockers)

    def test_delivery_key_mismatch_refuses_rehashed(self):
        r = self.plan()
        forged = copy.deepcopy(r.receipt)
        forged["delivery_key"] = "0" * 64
        forged["dedupe_key"] = "0" * 64
        v = verify_delivery_chain(self.spec, [_reseal(forged)])
        self.assertFalse(v.ok)
        self.assertIn("delivery_key_mismatch", v.blockers)

    def test_duplicate_acked_refuses(self):
        sender = lambda e: {"status": "acked", "ack_ref": "a1"}
        first = attempt_delivery(
            self.spec, self.watch, "chat", RECIP,
            now=NOW + 100, sender=sender, authorized=True)
        second = copy.deepcopy(first.receipt)
        second["sequence"] = 2
        second["prev_receipt_sha256"] = \
            first.receipt["receipt_sha256"]
        v = verify_delivery_chain(
            self.spec, [first.receipt, _reseal(second)])
        self.assertFalse(v.ok)
        self.assertIn("duplicate_acked_delivery", v.blockers)

    def test_watch_tamper_and_forged_honesty_refuse(self):
        bad = copy.deepcopy(self.watch)
        bad["outcome"] = "alert" if bad["outcome"] == "ok" else "ok"
        r = self.plan(watch=bad)
        self.assertFalse(r.ok)
        self.assertIn("watch_hash_mismatch", r.blockers)
        bad2 = copy.deepcopy(self.watch)
        bad2["honesty"] = dict(bad2["honesty"],
                               fixed_claimed=True)
        r2 = self.plan(watch=_reseal(bad2))
        self.assertFalse(r2.ok)
        self.assertIn("watch_honesty_mismatch", r2.blockers)

    def test_spec_caps_refuse_named_never_clamp(self):
        for kw, blocker in (
                ({"max_attempts": 99}, "max_attempts_invalid"),
                ({"cooldown_seconds": 10 ** 9},
                 "cooldown_invalid"),
                ({"channels": ["carrier_pigeon"]},
                 "channels_invalid"),
                ({"mode": "live-ish"}, "mode_unknown")):
            r = make_delivery_spec("x1", kw.pop("channels",
                                                 ["chat"]),
                                   [RECIP], **kw)
            self.assertFalse(r.ok)
            self.assertIn(blocker, r.blockers)
            self.assertTrue(is_known_delivery_blocker(blocker))

    def test_channel_recipient_allowlist(self):
        r = plan_delivery(self.spec, self.watch, "email",
                          RECIP, now=NOW + 100)
        self.assertIn("channel_not_allowlisted", r.blockers)
        other = hashlib.sha256(b"other").hexdigest()
        r = plan_delivery(self.spec, self.watch, "chat", other,
                          now=NOW + 100)
        self.assertIn("recipient_not_allowlisted", r.blockers)

    def test_secret_input_refused_no_echo(self):
        r = plan_delivery(self.spec, {"note": SECRET}, "chat",
                          RECIP, now=NOW + 100)
        self.assertFalse(r.ok)
        self.assertNotIn(SECRET, json.dumps(r.as_dict()))
        self.assertNotIn("x" * 24, render_delivery_result(r))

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
        self.assertEqual(verify_delivery_spec(self.spec), ())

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
        body = json.loads(out.getvalue())
        self.assertTrue(body["sender_not_injected_named"])
        self.assertFalse(body["sender_called"])
        self.assertFalse(body["external_send_claimed"])
        self.assertFalse(body["fixed_claimed"])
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
                     "PR788.md"):
            self.assertGreater(
                len((root / name).read_bytes()), 10240, name)
        census = (root / "tests/registry_census.py").read_text()
        self.assertIn("1187", census)


if __name__ == "__main__":
    unittest.main()
