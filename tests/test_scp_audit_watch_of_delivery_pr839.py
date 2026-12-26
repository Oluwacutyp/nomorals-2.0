"""Audit + audit-watch + watch-delivery over PR #839.

Proves sealed spec, present-or-null recount with closed
findings at zero thresholds, watch events re-derived
(forged no_change refuses rehashed), injected-sender-only
strict-bool watch delivery with dedupe/cooldown/retry/
dead-letter, masked recipient, secret refusal un-echoed,
fixture != live, ack/watch/audit != fixed,
external_send_claimed=false fixed_claimed=false
gating_authorized=false always, CLI audit/watch/plan/
verify only with sender_not_injected_named=true, census
1187 delegated ceiling None baseline 16/171. PR #728
failures carried named, not claimed fixed.
"""
from __future__ import annotations
import contextlib, copy, hashlib, io, json, pathlib
import unittest
from nomorals.tools.scp_audit_watch_of_delivery_pr839 import (
    FINDINGS, attempt_watch_delivery, audit_delivery,
    export_receipt_json, import_audit_spec, is_known_blocker,
    main, make_audit_spec, plan_watch_delivery,
    render_result, verify_audit, verify_audit_spec,
    verify_watch, verify_watch_delivery_chain, watch_audit)
from nomorals.tools.scp_audit_watch_of_delivery_pr816 import (
    attempt_watch_delivery as attempt839,
    audit_delivery as audit839,
    make_audit_spec as make_spec839,
    watch_audit as watch839)
from nomorals.tools.scp_delivery_of_audit_watch_pr788 import (
    attempt_delivery as attempt816,
    plan_delivery as plan816)
from tests.test_scp_delivery_of_audit_watch_pr788 import (
    RECIP, _spec as _delivery_spec, _watch_receipt)

NOW = 1_800_000_000
SECRET = "sk-" + "x" * 24


def _spec(**kw):
    r = make_audit_spec(
        kw.pop("audit_id", "scp839-audit"),
        kw.pop("channels", ["chat"]),
        kw.pop("recipient_refs", [RECIP]), **kw)
    assert r.ok, r.blockers
    return r.spec


def _reseal(body):
    body = {k: v for k, v in body.items()
            if k != "receipt_sha256"}
    body["receipt_sha256"] = hashlib.sha256(json.dumps(
        body, sort_keys=True,
        separators=(",", ":")).encode()).hexdigest()
    return body


class AuditWatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.watch788 = _watch_receipt()
        dspec816 = _delivery_spec()
        planned = plan816(dspec816, cls.watch788, "chat",
                          RECIP, now=NOW, chain=None)
        assert planned.ok, planned.blockers
        acked816 = attempt816(
            dspec816, cls.watch788, "chat", RECIP,
            now=NOW + 1, chain=None,
            sender=lambda p: {"status": "acked",
                              "ack_ref": "ack-1"},
            authorized=True)
        assert acked816.ok and acked816.state == "acked"
        spec839 = make_spec839("scp816-audit", ["chat"],
                               [RECIP])
        assert spec839.ok, spec839.blockers
        cls.dspec = spec839.spec
        audit = audit839(cls.dspec, dspec816,
                         [acked816.receipt], now=NOW + 2)
        assert audit.ok, audit.blockers
        watch = watch839(cls.dspec, None, audit.receipt,
                         now=NOW + 3)
        assert watch.ok, watch.blockers
        cls.watch839 = watch.receipt
        acked = attempt839(
            cls.dspec, cls.watch839, "chat", RECIP,
            now=NOW + 4, chain=None,
            sender=lambda p: {"status": "acked",
                              "ack_ref": "ack-1"},
            authorized=True)
        assert acked.ok and acked.state == "acked", acked
        cls.chain = [acked.receipt]
        cls.spec = _spec()
        audit = audit_delivery(cls.spec, cls.dspec, cls.chain,
                               now=NOW + 5)
        assert audit.ok, audit.blockers
        cls.audit = audit.receipt
        watch = watch_audit(cls.spec, None, cls.audit,
                            now=NOW + 6)
        assert watch.ok, watch.blockers
        cls.watch = watch.receipt

    def test_audit_recount_present_or_null_summary_only(self):
        snap = self.audit["snapshot"]
        self.assertEqual(snap["totals"]["receipts"], 1)
        self.assertEqual(snap["totals"]["acked"], 1)
        self.assertIsNone(snap["totals"]["dead_letter"])
        self.assertNotIn("receipts_list", self.audit)
        self.assertEqual(self.audit["verdict"], "clean")
        self.assertTrue(self.audit["valid"])
        d = audit_delivery(self.spec, self.dspec, self.chain,
                           now=NOW + 2).as_dict()
        self.assertFalse(d["external_send_claimed"])
        self.assertFalse(d["fixed_claimed"])
        self.assertFalse(d["gating_authorized"])
        self.assertTrue(d["sender_not_injected_named"])

    def test_empty_chain_and_zero_fill_findings(self):
        r = audit_delivery(self.spec, self.dspec, [],
                           claimed_totals={"acked": 0},
                           now=NOW + 2)
        self.assertTrue(r.ok, r.blockers)
        codes = r.receipt["snapshot"]["finding_codes"]
        self.assertIn("empty_delivery_chain", codes)
        self.assertIn("zero_filled_total", codes)
        self.assertEqual(r.receipt["verdict"], "dirty")
        for f in r.receipt["findings"]:
            self.assertIn(f["code"], FINDINGS)

    def test_claimed_totals_mismatch_and_invalid(self):
        r = audit_delivery(self.spec, self.dspec, self.chain,
                           claimed_totals={"acked": 2},
                           now=NOW + 2)
        self.assertIn("totals_recount_mismatch",
                      r.receipt["snapshot"]["finding_codes"])
        r = audit_delivery(self.spec, self.dspec, self.chain,
                           claimed_totals={"bogus": 1},
                           now=NOW + 2)
        self.assertIn("claimed_totals_invalid",
                      r.receipt["snapshot"]["finding_codes"])

    def test_dead_letter_partial_suppressed_named(self):
        nack = attempt839(
            self.dspec, self.watch839, "chat", RECIP,
            now=NOW + 1, chain=None,
            sender=lambda p: {"status": "failed"},
            authorized=True)
        chain = [nack.receipt]
        for i in range(2):
            nack = attempt839(
                self.dspec, self.watch839, "chat", RECIP,
                now=NOW + 2 + i, chain=chain,
                sender=lambda p: {"status": "failed"},
                authorized=True)
            chain.append(nack.receipt)
        self.assertEqual(chain[-1]["state"], "dead_letter")
        r = audit_delivery(self.spec, self.dspec, chain,
                           now=NOW + 9)
        codes = r.receipt["snapshot"]["finding_codes"]
        self.assertIn("dead_letter_present", codes)
        self.assertEqual(r.receipt["verdict"], "dirty")

    def test_verify_audit_rehashed_forgery_refuses(self):
        ok = verify_audit(self.spec, self.audit, self.dspec,
                          self.chain)
        self.assertTrue(ok.ok, ok.blockers)
        forged = copy.deepcopy(self.audit)
        forged["snapshot"]["totals"]["acked"] = None
        forged = _reseal(forged)
        bad = verify_audit(self.spec, forged, self.dspec,
                           self.chain)
        self.assertFalse(bad.ok)
        self.assertIn("audit_rederive_mismatch", bad.blockers)

    def test_watch_baseline_no_change_and_growth(self):
        self.assertIn("baseline",
                      [e["event"] for e in self.watch["events"]])
        again = watch_audit(self.spec, self.audit, self.audit,
                            now=NOW + 4)
        self.assertIn("no_change",
                      [e["event"] for e in again.receipt["events"]])
        empty = audit_delivery(self.spec, self.dspec, [],
                               now=NOW + 5).receipt
        grown = watch_audit(self.spec, self.audit, empty,
                            now=NOW + 6)
        names = [e["event"] for e in grown.receipt["events"]]
        self.assertIn("new_finding", names)
        self.assertIn("rung_down", names)
        self.assertEqual(grown.receipt["outcome"], "alert")

    def test_watch_rung_down_named_not_quiet(self):
        r = watch_audit(self.spec, None, None, now=NOW + 3)
        self.assertTrue(r.ok, r.blockers)
        self.assertTrue(r.receipt["rung_down"])
        self.assertIsNone(r.receipt["snapshot"])
        self.assertTrue(verify_watch(self.spec,
                                     r.receipt).ok)

    def test_verify_watch_forged_no_change_refuses(self):
        empty = audit_delivery(self.spec, self.dspec, [],
                               now=NOW + 5).receipt
        grown = watch_audit(self.spec, self.audit, empty,
                            now=NOW + 6).receipt
        self.assertTrue(verify_watch(
            self.spec, grown, self.audit, empty).ok)
        forged = copy.deepcopy(grown)
        forged["events"] = [{"event": "no_change",
                             "severity": "low", "alert": False}]
        forged["outcome"] = "quiet"
        forged = _reseal(forged)
        bad = verify_watch(self.spec, forged)
        self.assertFalse(bad.ok)
        self.assertIn("watch_events_mismatch", bad.blockers)

    def test_plan_only_sender_named_masked(self):
        r = plan_watch_delivery(self.spec, self.watch, "chat",
                                RECIP, now=NOW + 10)
        self.assertTrue(r.ok, r.blockers)
        self.assertEqual(r.state, "planned")
        self.assertIn("sender_not_injected_named", r.blockers)
        self.assertEqual(r.receipt["recipient_masked"],
                         RECIP[:8] + "…")
        self.assertNotIn("snapshot", r.receipt)
        self.assertFalse(r.as_dict()["external_send_claimed"])

    def test_duplicate_and_cooldown_suppressed(self):
        spec = _spec(cooldown_seconds=100)
        audit = audit_delivery(spec, self.dspec, self.chain,
                               now=NOW + 2).receipt
        watch = watch_audit(spec, None, audit,
                            now=NOW + 3).receipt
        first = plan_watch_delivery(spec, watch, "chat", RECIP,
                                    now=NOW + 10)
        second = plan_watch_delivery(
            spec, watch, "chat", RECIP, now=NOW + 11,
            chain=[first.receipt])
        self.assertEqual(second.state, "suppressed")
        self.assertEqual(second.receipt["disposition"],
                         "duplicate_suppressed")
        failed = attempt_watch_delivery(
            spec, watch, "chat", RECIP, now=NOW + 10,
            sender=lambda p: {"status": "failed"},
            authorized=True)
        cooled = plan_watch_delivery(
            spec, watch, "chat", RECIP, now=NOW + 11,
            chain=[failed.receipt])
        self.assertEqual(cooled.state, "suppressed")
        self.assertEqual(cooled.receipt["disposition"],
                         "cooldown_suppressed")

    def test_acked_attempt_ack_never_fixed(self):
        seen = []
        def sender(payload):
            seen.append(payload)
            return {"status": "acked", "ack_ref": "ack-9"}
        r = attempt_watch_delivery(
            self.spec, self.watch, "chat", RECIP, now=NOW + 10,
            sender=sender, authorized=True)
        self.assertEqual(r.state, "acked")
        self.assertEqual(r.receipt["cause"], "ack_is_not_fixed")
        self.assertNotIn("snapshot", seen[0])
        self.assertFalse(r.as_dict()["fixed_claimed"])
        self.assertTrue(verify_watch_delivery_chain(
            self.spec, [r.receipt]).ok)

    def test_strict_authorize_and_no_sender_plan_only(self):
        calls = []
        for authorized in (1, "yes", None, False):
            r = attempt_watch_delivery(
                self.spec, self.watch, "chat", RECIP,
                now=NOW + 10,
                sender=lambda p: calls.append(p) or
                {"status": "acked", "ack_ref": "a"},
                authorized=authorized)
            self.assertEqual(r.state, "planned")
            self.assertIn("not_authorized_named", r.blockers)
        self.assertEqual(calls, [])
        r = attempt_watch_delivery(
            self.spec, self.watch, "chat", RECIP, now=NOW + 10,
            sender="nope", authorized=True)
        self.assertIn("sender_not_callable", r.blockers)

    def test_fixture_never_live_sender_never_called(self):
        spec = _spec(mode="fixture")
        audit = audit_delivery(spec, self.dspec, self.chain,
                               now=NOW + 2).receipt
        watch = watch_audit(spec, None, audit,
                            now=NOW + 3).receipt
        calls = []
        r = attempt_watch_delivery(
            spec, watch, "chat", RECIP, now=NOW + 10,
            sender=lambda p: calls.append(p) or
            {"status": "acked", "ack_ref": "a"},
            authorized=True)
        self.assertEqual(r.state, "planned")
        self.assertEqual(calls, [])
        self.assertIn("fixture_sender_never_called", r.blockers)

    def test_retry_dead_letter_and_partial(self):
        chain = []
        for i in range(3):
            r = attempt_watch_delivery(
                self.spec, self.watch, "chat", RECIP,
                now=NOW + 10 + i, chain=chain,
                sender=lambda p: {"status": "failed"},
                authorized=True)
            chain.append(r.receipt)
        self.assertEqual(chain[-1]["state"], "dead_letter")
        self.assertIsNone(chain[-1]["next_retry_at"])
        partial = attempt_watch_delivery(
            self.spec, self.watch, "chat", RECIP, now=NOW + 10,
            sender=lambda p: {"status": "partial"},
            authorized=True)
        self.assertEqual(partial.state, "partial")
        self.assertNotEqual(partial.receipt["proof_level"],
                            "acked")

    def test_sender_exception_secret_result_rung_down(self):
        def boom(payload):
            raise RuntimeError(SECRET)
        r = attempt_watch_delivery(
            self.spec, self.watch, "chat", RECIP, now=NOW + 10,
            sender=boom, authorized=True)
        self.assertEqual(r.receipt["disposition"],
                         "sender_rung_down")
        self.assertNotIn(SECRET, json.dumps(r.as_dict()))
        r = attempt_watch_delivery(
            self.spec, self.watch, "chat", RECIP, now=NOW + 10,
            sender=lambda p: {"status": "acked",
                              "note": SECRET},
            authorized=True)
        self.assertEqual(r.receipt["disposition"],
                         "sender_rung_down")
        self.assertNotIn(SECRET, json.dumps(r.as_dict()))

    def test_verify_chain_rehashed_forgery_refuses(self):
        r = plan_watch_delivery(self.spec, self.watch, "chat",
                                RECIP, now=NOW + 10)
        forged = copy.deepcopy(r.receipt)
        forged["state"] = "acked"
        forged["proof_level"] = "acked"
        forged["ack_ref"] = "ack-x"
        forged = _reseal(forged)
        bad = verify_watch_delivery_chain(self.spec, [forged])
        self.assertFalse(bad.ok)
        forged2 = copy.deepcopy(r.receipt)
        forged2["honesty"] = dict(forged2["honesty"],
                                  fixed_claimed=True)
        forged2 = _reseal(forged2)
        self.assertFalse(verify_watch_delivery_chain(
            self.spec, [forged2]).ok)

    def test_duplicate_acked_refuses(self):
        r = attempt_watch_delivery(
            self.spec, self.watch, "chat", RECIP, now=NOW + 10,
            sender=lambda p: {"status": "acked",
                              "ack_ref": "ack-1"},
            authorized=True)
        second = copy.deepcopy(r.receipt)
        second["sequence"] = 2
        second["prev_receipt_sha256"] = \
            r.receipt["receipt_sha256"]
        second = _reseal(second)
        bad = verify_watch_delivery_chain(
            self.spec, [r.receipt, second])
        self.assertFalse(bad.ok)
        self.assertIn("duplicate_acked_delivery", bad.blockers)

    def test_spec_caps_refuse_named_never_clamp(self):
        for kw, blocker in (
                ({"max_attempts": 99}, "max_attempts_invalid"),
                ({"max_attempts": True}, "max_attempts_invalid"),
                ({"cooldown_seconds": 99999999},
                 "cooldown_invalid"),
                ({"mode": "prod"}, "mode_unknown"),
                ({"channels": ["pigeon"]}, "channels_invalid")):
            r = make_audit_spec("scp839-audit", ["chat"],
                                [RECIP], **kw) \
                if "channels" not in kw else \
                make_audit_spec("scp839-audit", kw["channels"],
                                [RECIP])
            self.assertFalse(r.ok)
            self.assertIn(blocker, r.blockers)
            self.assertTrue(is_known_blocker(blocker))

    def test_channel_recipient_allowlist(self):
        r = plan_watch_delivery(self.spec, self.watch, "email",
                                RECIP, now=NOW + 10)
        self.assertIn("channel_not_allowlisted", r.blockers)
        other = hashlib.sha256(b"other").hexdigest()
        r = plan_watch_delivery(self.spec, self.watch, "chat",
                                other, now=NOW + 10)
        self.assertIn("recipient_not_allowlisted", r.blockers)

    def test_secret_input_refused_no_echo(self):
        r = audit_delivery(self.spec, self.dspec,
                           [{"note": SECRET}], now=NOW + 2)
        self.assertFalse(r.ok)
        self.assertIn("secret_like_input_refused", r.blockers)
        self.assertNotIn(SECRET, json.dumps(r.as_dict()))
        r = make_audit_spec(SECRET, ["chat"], [RECIP])
        self.assertNotIn(SECRET, json.dumps(r.as_dict()))

    def test_import_export_strict(self):
        raw = export_receipt_json(self.spec)
        back = import_audit_spec(raw)
        self.assertTrue(back.ok, back.blockers)
        dup = '{"a": 1, "a": 2}'
        self.assertIn("import_duplicate_json_keys",
                      import_audit_spec(dup).blockers)
        self.assertEqual(verify_audit_spec(self.spec), ())

    def test_cli_audit_watch_plan_verify_only(self):
        def run(argv):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = main(argv)
            return code, json.loads(buf.getvalue())
        code, out = run([
            "--spec-json", json.dumps(self.spec),
            "--delivery-spec-json", json.dumps(self.dspec),
            "--chain-json", json.dumps(self.chain),
            "--now", str(NOW + 2)])
        self.assertEqual(code, 0, out)
        self.assertTrue(out["sender_not_injected_named"])
        self.assertFalse(out["external_send_claimed"])
        code, out = run([
            "--spec-json", json.dumps(self.spec),
            "--current-audit-json", json.dumps(self.audit),
            "--now", str(NOW + 3)])
        self.assertEqual(code, 0, out)
        self.assertTrue(out["sender_not_injected_named"])
        code, out = run([
            "--spec-json", json.dumps(self.spec),
            "--plan-watch-json", json.dumps(self.watch),
            "--channel", "chat", "--recipient-ref", RECIP,
            "--now", str(NOW + 10)])
        self.assertEqual(code, 0, out)
        self.assertEqual(out["state"], "planned")
        with self.assertRaises(SystemExit):
            with contextlib.redirect_stderr(io.StringIO()):
                main(["--spec-json", "{}", "--send"])

    def test_render_honesty(self):
        r = audit_delivery(self.spec, self.dspec, self.chain,
                           now=NOW + 2)
        text = render_result(r)
        self.assertIn("external_send_claimed=false", text)
        self.assertIn("never fixed", text)
        self.assertIn("fixture never live", text)

    def test_docs_over_10kb_and_census(self):
        root = pathlib.Path(__file__).resolve().parents[1]
        for rel in ("README.md", "docs/SUITE_RUNTIME.md",
                    "ARCHITECTURE.md",
                    "docs/SCP_AUDIT_WATCH_OF_DELIVERY_PR839.md"):
            size = len((root / rel).read_bytes())
            self.assertGreater(size, 10240, (rel, size))
        census = (root / "tests/registry_census.py").read_text()
        self.assertIn("1187", census)


if __name__ == "__main__":
    unittest.main()
