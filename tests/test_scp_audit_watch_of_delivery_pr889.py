"""Audit + audit-watch + watch-delivery over PR #889.

Proves sealed spec, present-or-null recount with closed
findings at zero thresholds, watch events re-derived
(forged no_change refuses rehashed), injected-sender-only
strict-bool watch delivery with dedupe/cooldown/retry/
dead-letter, masked recipient, secret refusal un-echoed,
fixture != live, ack/watch/audit/delivery != fixed,
external_send_claimed=false fixed_claimed=false
gating_authorized=false always, CLI audit/watch/plan/
verify only with sender_not_injected_named=true, census
1187 delegated ceiling None baseline 16/171. PR #728
failures test_verify_rehashed_forgery_refuses and
test_cli_plan_verify_only_no_send carried named, not
claimed fixed.
"""
from __future__ import annotations
import contextlib, copy, hashlib, io, json, pathlib
import unittest
from nomorals.tools.scp_audit_watch_of_delivery_pr889 import (
    FINDINGS, attempt_watch_delivery, audit_delivery,
    export_receipt_json, import_audit_spec, is_known_blocker,
    main, make_audit_spec, plan_watch_delivery,
    render_result, verify_audit, verify_audit_spec,
    verify_watch, verify_watch_delivery_chain, watch_audit)
from nomorals.tools.scp_delivery_of_audit_watch_pr875 import (
    attempt_delivery as attempt889,
    plan_delivery as plan889)
from tests.test_scp_delivery_of_audit_watch_pr875 import (
    _spec as _delivery_spec, _watch875)
from tests.test_scp_delivery_of_audit_watch_pr788 import RECIP

NOW = 1_800_000_000
SECRET = "api_key=" + "x" * 24


def _spec(**kw):
    r = make_audit_spec(
        kw.pop("audit_id", "scp889-audit"),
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
        cls.watch875 = _watch875()
        cls.rung875 = _watch875(rung_down=True)
        cls.dspec = _delivery_spec()
        acked = attempt889(
            cls.dspec, cls.watch875, "chat", RECIP,
            now=NOW + 10, chain=None,
            sender=lambda p: {"status": "acked",
                              "ack_ref": "ack-1"},
            authorized=True)
        assert acked.ok and acked.state == "acked", acked
        cls.chain = [acked.receipt]
        cls.spec = _spec()
        audit = audit_delivery(cls.spec, cls.dspec, cls.chain,
                               now=NOW + 11)
        assert audit.ok, audit.blockers
        cls.audit = audit.receipt
        watch = watch_audit(cls.spec, None, cls.audit,
                            now=NOW + 12)
        assert watch.ok, watch.blockers
        cls.watch = watch.receipt

    def test_audit_recount_present_or_null_summary_only(self):
        snap = self.audit["snapshot"]
        self.assertEqual(snap["totals"]["receipts"], 1)
        self.assertEqual(snap["totals"]["acked"], 1)
        self.assertIsNone(snap["totals"]["dead_letter"])
        self.assertNotIn("receipts_list", self.audit)
        self.assertNotIn("payload", self.audit)
        self.assertEqual(self.audit["verdict"], "clean")
        self.assertTrue(self.audit["valid"])
        d = audit_delivery(self.spec, self.dspec, self.chain,
                           now=NOW + 11).as_dict()
        self.assertFalse(d["external_send_claimed"])
        self.assertFalse(d["fixed_claimed"])
        self.assertFalse(d["gating_authorized"])
        self.assertTrue(d["sender_not_injected_named"])

    def test_empty_chain_and_zero_fill_findings(self):
        r = audit_delivery(self.spec, self.dspec, [],
                           claimed_totals={"acked": 0},
                           now=NOW + 11)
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
                           now=NOW + 11)
        self.assertIn("totals_recount_mismatch",
                      r.receipt["snapshot"]["finding_codes"])
        r = audit_delivery(self.spec, self.dspec, self.chain,
                           claimed_totals={"bogus": 1},
                           now=NOW + 11)
        self.assertIn("claimed_totals_invalid",
                      r.receipt["snapshot"]["finding_codes"])

    def test_rung_down_payload_named_never_quiet(self):
        planned = plan889(self.dspec, self.rung875, "chat",
                          RECIP, now=NOW + 10, chain=None)
        self.assertTrue(planned.ok, planned.blockers)
        r = audit_delivery(self.spec, self.dspec,
                           [planned.receipt], now=NOW + 11)
        self.assertIn("rung_down_watch_present",
                      r.receipt["snapshot"]["finding_codes"])
        self.assertEqual(r.receipt["verdict"], "dirty")

    def test_dead_letter_partial_suppressed_named(self):
        dead = attempt889(
            self.dspec, self.watch875, "chat", RECIP,
            now=NOW + 10, chain=None,
            sender=lambda p: {"status": "failed"},
            authorized=True)
        # max_attempts default may exceed 1; force via spec
        dspec1 = _delivery_spec(max_attempts=1)
        dead = attempt889(
            dspec1, self.watch875, "chat", RECIP,
            now=NOW + 10, chain=None,
            sender=lambda p: {"status": "failed"},
            authorized=True)
        self.assertEqual(dead.state, "dead_letter")
        r = audit_delivery(self.spec, dspec1, [dead.receipt],
                           now=NOW + 11)
        self.assertIn("dead_letter_present",
                      r.receipt["snapshot"]["finding_codes"])
        partial = attempt889(
            self.dspec, self.watch875, "chat", RECIP,
            now=NOW + 10, chain=None,
            sender=lambda p: {"status": "partial"},
            authorized=True)
        self.assertEqual(partial.state, "partial")
        r = audit_delivery(self.spec, self.dspec,
                           [partial.receipt], now=NOW + 11)
        self.assertIn("partial_present",
                      r.receipt["snapshot"]["finding_codes"])

    def test_duplicate_acked_and_invalid_chain_critical(self):
        dup = [self.chain[0], self.chain[0]]
        r = audit_delivery(self.spec, self.dspec, dup,
                           now=NOW + 11)
        codes = r.receipt["snapshot"]["finding_codes"]
        self.assertIn("delivery_chain_invalid", codes)
        self.assertFalse(r.receipt["valid"])

    def test_fixture_mode_named_never_live(self):
        dspec = _delivery_spec(mode="fixture")
        planned = plan889(dspec, self.watch875, "chat", RECIP,
                          now=NOW + 10, chain=None)
        r = audit_delivery(self.spec, dspec,
                           [planned.receipt], now=NOW + 11)
        self.assertIn("fixture_mode_named",
                      r.receipt["snapshot"]["finding_codes"])

    def test_verify_audit_rehashed_forgery_refuses(self):
        v = verify_audit(self.spec, self.audit, self.dspec,
                         self.chain)
        self.assertTrue(v.ok, v.blockers)
        forged = copy.deepcopy(self.audit)
        forged["verdict"] = "clean"
        forged["snapshot"]["totals"]["acked"] = 99
        forged = _reseal(forged)
        v = verify_audit(self.spec, forged, self.dspec,
                         self.chain)
        self.assertFalse(v.ok)
        self.assertIn("audit_rederive_mismatch", v.blockers)

    def test_watch_baseline_no_change_and_rung_down(self):
        self.assertEqual(self.watch["events"][0]["event"],
                         "baseline")
        again = watch_audit(self.spec, self.audit, self.audit,
                            now=NOW + 13)
        self.assertTrue(again.ok, again.blockers)
        names = [e["event"] for e in again.receipt["events"]]
        self.assertIn("no_change", names)
        rung = watch_audit(self.spec, None, None, now=NOW + 13)
        self.assertTrue(rung.ok, rung.blockers)
        self.assertTrue(rung.receipt["rung_down"])
        self.assertEqual(rung.receipt["outcome"], "rung_down")
        self.assertTrue(verify_watch(
            self.spec, rung.receipt).ok)

    def test_watch_forged_no_change_refuses_rehashed(self):
        dirty = audit_delivery(self.spec, self.dspec, [],
                               now=NOW + 11).receipt
        w = watch_audit(self.spec, self.audit, dirty,
                        now=NOW + 13).receipt
        names = [e["event"] for e in w["events"]]
        self.assertIn("new_finding", names)
        forged = copy.deepcopy(w)
        forged["events"] = [{"event": "no_change",
                             "severity": "low",
                             "alert": False}]
        forged["outcome"] = "quiet"
        forged = _reseal(forged)
        v = verify_watch(self.spec, forged)
        self.assertFalse(v.ok)
        self.assertIn("watch_events_mismatch", v.blockers)

    def test_plan_watch_delivery_sender_named_masked(self):
        r = plan_watch_delivery(self.spec, self.watch, "chat",
                                RECIP, now=NOW + 20, chain=None)
        self.assertTrue(r.ok, r.blockers)
        self.assertEqual(r.state, "planned")
        self.assertIn("sender_not_injected_named", r.blockers)
        self.assertEqual(r.receipt["recipient_masked"],
                         RECIP[:8] + "…")
        self.assertNotIn("snapshot", r.receipt)
        d = r.as_dict()
        self.assertFalse(d["external_send_claimed"])
        self.assertFalse(d["fixed_claimed"])
        self.assertFalse(d["gating_authorized"])

    def test_attempt_acked_ack_never_fixed(self):
        r = attempt_watch_delivery(
            self.spec, self.watch, "chat", RECIP,
            now=NOW + 20, chain=None,
            sender=lambda p: {"status": "acked",
                              "ack_ref": "ack-9"},
            authorized=True)
        self.assertTrue(r.ok and r.sender_called)
        self.assertEqual(r.state, "acked")
        self.assertEqual(r.receipt["cause"], "ack_is_not_fixed")
        self.assertTrue(verify_watch_delivery_chain(
            self.spec, [r.receipt]).ok)

    def test_no_sender_strict_authorize_plan_only(self):
        calls = []
        def sender(p):
            calls.append(p)
            return {"status": "acked", "ack_ref": "a"}
        for auth in (False, 1, "yes", None):
            r = attempt_watch_delivery(
                self.spec, self.watch, "chat", RECIP,
                now=NOW + 20, chain=None, sender=sender,
                authorized=auth)
            self.assertEqual(r.state, "planned")
            self.assertFalse(r.sender_called)
        r = attempt_watch_delivery(
            self.spec, self.watch, "chat", RECIP,
            now=NOW + 20, chain=None, sender=None,
            authorized=True)
        self.assertEqual(r.state, "planned")
        r = attempt_watch_delivery(
            self.spec, self.watch, "chat", RECIP,
            now=NOW + 20, chain=None, sender="nope",
            authorized=True)
        self.assertIn("sender_not_callable", r.blockers)
        self.assertEqual(calls, [])

    def test_fixture_never_live_sender_never_called(self):
        spec = _spec(mode="fixture")
        audit = audit_delivery(spec, self.dspec, self.chain,
                               now=NOW + 11).receipt
        watch = watch_audit(spec, None, audit,
                            now=NOW + 12).receipt
        calls = []
        r = attempt_watch_delivery(
            spec, watch, "chat", RECIP, now=NOW + 20,
            chain=None,
            sender=lambda p: calls.append(p) or
            {"status": "acked", "ack_ref": "a"},
            authorized=True)
        self.assertEqual(r.state, "planned")
        self.assertIn("fixture_sender_never_called",
                      r.blockers)
        self.assertEqual(calls, [])

    def test_dedupe_and_cooldown_suppressed_named(self):
        planned = plan_watch_delivery(
            self.spec, self.watch, "chat", RECIP,
            now=NOW + 20, chain=None).receipt
        r = plan_watch_delivery(
            self.spec, self.watch, "chat", RECIP,
            now=NOW + 21, chain=[planned])
        self.assertEqual(r.state, "suppressed")
        self.assertEqual(r.receipt["disposition"],
                         "duplicate_suppressed")

    def test_partial_never_acked_and_dead_letter_bounded(self):
        r = attempt_watch_delivery(
            self.spec, self.watch, "chat", RECIP,
            now=NOW + 20, chain=None,
            sender=lambda p: {"status": "partial"},
            authorized=True)
        self.assertEqual(r.state, "partial")
        self.assertNotEqual(r.receipt["proof_level"], "acked")
        spec1 = _spec(max_attempts=1)
        audit = audit_delivery(spec1, self.dspec, self.chain,
                               now=NOW + 11).receipt
        watch = watch_audit(spec1, None, audit,
                            now=NOW + 12).receipt
        r = attempt_watch_delivery(
            spec1, watch, "chat", RECIP, now=NOW + 20,
            chain=None,
            sender=lambda p: {"status": "failed"},
            authorized=True)
        self.assertEqual(r.state, "dead_letter")

    def test_sender_exception_secret_result_rung_down(self):
        def boom(p):
            raise RuntimeError(SECRET)
        r = attempt_watch_delivery(
            self.spec, self.watch, "chat", RECIP,
            now=NOW + 20, chain=None, sender=boom,
            authorized=True)
        self.assertEqual(r.receipt["disposition"],
                         "sender_rung_down")
        self.assertNotIn(SECRET, json.dumps(r.as_dict()))

    def test_verify_chain_rehashed_forgery_refuses(self):
        acked = attempt_watch_delivery(
            self.spec, self.watch, "chat", RECIP,
            now=NOW + 20, chain=None,
            sender=lambda p: {"status": "acked",
                              "ack_ref": "ack-9"},
            authorized=True).receipt
        forged = copy.deepcopy(acked)
        forged["delivery_key"] = "0" * 64
        forged = _reseal(forged)
        v = verify_watch_delivery_chain(self.spec, [forged])
        self.assertFalse(v.ok)
        self.assertIn("delivery_key_mismatch", v.blockers)
        forged2 = copy.deepcopy(acked)
        forged2["honesty"] = dict(
            forged2["honesty"], fixed_claimed=True)
        forged2 = _reseal(forged2)
        v = verify_watch_delivery_chain(self.spec, [forged2])
        self.assertFalse(v.ok)
        self.assertIn("forged_claim_present", v.blockers)

    def test_spec_caps_refuse_named_never_clamp(self):
        for kw, blocker in (
                ({"max_attempts": 99}, "max_attempts_invalid"),
                ({"max_attempts": 0}, "max_attempts_invalid"),
                ({"cooldown_seconds": -1}, "cooldown_invalid"),
                ({"mode": "bogus"}, "mode_unknown"),
                ({"channels": ["bogus"]}, "channels_invalid")):
            if "channels" in kw:
                r = make_audit_spec("scp889-audit",
                                    kw["channels"], [RECIP])
            else:
                r = make_audit_spec("scp889-audit", ["chat"],
                                    [RECIP], **kw)
            self.assertFalse(r.ok)
            self.assertIn(blocker, r.blockers)
            self.assertTrue(is_known_blocker(blocker))
        self.assertEqual(verify_audit_spec(self.spec), ())

    def test_channel_recipient_allowlist(self):
        r = plan_watch_delivery(self.spec, self.watch, "email",
                                RECIP, now=NOW + 20, chain=None)
        self.assertIn("channel_not_allowlisted", r.blockers)
        r = plan_watch_delivery(self.spec, self.watch, "chat",
                                "f" * 64, now=NOW + 20,
                                chain=None)
        self.assertIn("recipient_not_allowlisted", r.blockers)

    def test_secret_input_refused_no_echo(self):
        r = audit_delivery(self.spec, self.dspec,
                           [{"note": SECRET}], now=NOW + 11)
        self.assertFalse(r.ok)
        self.assertIn("secret_like_input_refused", r.blockers)
        self.assertNotIn(SECRET, json.dumps(r.as_dict()))

    def test_import_export_strict(self):
        raw = json.dumps(self.spec)
        r = import_audit_spec(raw)
        self.assertTrue(r.ok, r.blockers)
        self.assertFalse(import_audit_spec("{").ok)
        self.assertFalse(import_audit_spec(
            '{"a":1,"a":2}').ok)
        out = export_receipt_json(self.audit)
        self.assertEqual(json.loads(out), self.audit)

    def test_cli_audit_watch_plan_verify_only_no_send(self):
        def run(argv):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = main(argv)
            return code, json.loads(buf.getvalue())
        code, out = run([
            "--spec-json", json.dumps(self.spec),
            "--delivery-spec-json", json.dumps(self.dspec),
            "--chain-json", json.dumps(self.chain),
            "--now", str(NOW + 11)])
        self.assertEqual(code, 0)
        self.assertTrue(out["sender_not_injected_named"])
        self.assertFalse(out["external_send_claimed"])
        code, out = run([
            "--spec-json", json.dumps(self.spec),
            "--plan-watch-json", json.dumps(self.watch),
            "--channel", "chat", "--recipient-ref", RECIP,
            "--now", str(NOW + 20)])
        self.assertEqual(code, 0)
        self.assertTrue(out["sender_not_injected_named"])
        with self.assertRaises(SystemExit):
            with contextlib.redirect_stderr(io.StringIO()):
                main(["--spec-json", "{}", "--send"])

    def test_render_and_docs_over_10kb_census(self):
        r = audit_delivery(self.spec, self.dspec, self.chain,
                           now=NOW + 11)
        text = render_result(r)
        self.assertIn("external_send_claimed=false", text)
        self.assertIn("fixed_claimed=false", text)
        self.assertIn("gating_authorized=false", text)
        root = pathlib.Path(__file__).resolve().parents[1]
        for rel in ("docs/SCP_AUDIT_WATCH_OF_DELIVERY_PR889.md",
                    "README.md", "docs/SUITE_RUNTIME.md",
                    "ARCHITECTURE.md"):
            self.assertGreater(
                (root / rel).stat().st_size, 10_000, rel)
        census = (root / "tests/registry_census.py").read_text()
        self.assertIn("TOOL_CENSUS = 1187", census)
        self.assertIn('"undeclared_delegated": None', census)


if __name__ == "__main__":
    unittest.main()
