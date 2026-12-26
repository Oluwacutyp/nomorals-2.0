"""Plain-word watch delivery execution tests (PR154 successor).

Verified plan -> strict authorize + injected sender only,
ack hashes, fixture never live proof, ack is not fixed,
verify binds receipt to plan without re-sending. Real
scratch-filesystem persist/snapshot/diagnose/recover/watch
chain, as in the PR154 plan suite.
"""
import copy
import hashlib
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from nomorals.tools.plain_word import (
    diagnose_learned_store,
    execute_learned_recovery_audit_watch_delivery,
    learned_store_fingerprint, persist_learned_store,
    plan_learned_recovery_audit_watch_delivery,
    recover_learned_store, snapshot_learned_store,
    verify_learned_recovery_audit_watch_delivery_receipt,
    watch_learned_recovery_audit)
from tests.test_plain_word_learned_audit import entry

NOW = datetime.now(timezone.utc).replace(
    microsecond=0) + timedelta(hours=1)


class WatchDeliveryExecuteTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="learned-watch-exec-")
        self.path = os.path.join(self.dir, "learned.json")
        self.backup = os.path.join(self.dir, "backup.json")
        self.store = [entry()]
        self.fp = learned_store_fingerprint(self.store)

    def alert_watch(self):
        out = persist_learned_store(
            self.store, self.path, authorize=True,
            dry_run=False,
            approval={"approved": True,
                      "approver": "host-brain",
                      "store_fingerprint": self.fp})
        self.assertEqual(out["status"], "persisted", out)
        snap = snapshot_learned_store(
            self.path, self.backup, authorize=True,
            dry_run=False)
        diag = diagnose_learned_store(self.path)
        with open(self.path, "wb") as fh:
            fh.write(b'{"schema": torn')
        rec = recover_learned_store(
            self.path, backup_path=self.backup, authorize=True,
            dry_run=False,
            approval={"approved": True,
                      "approver": "host-brain",
                      "source_fingerprint": self.fp})
        kw = {"backup_path": self.backup, "as_of": NOW,
              "spec": {"max_backup_age_seconds": 86400},
              "diagnose_receipt": diag,
              "snapshot_receipt": snap,
              "recovery_receipt": rec}
        first = watch_learned_recovery_audit(self.path, **kw)
        with open(self.path, "wb") as fh:
            fh.write(b'{"schema": torn')
        watch = watch_learned_recovery_audit(
            self.path, previous_audit_receipt=first[
                "current_audit_receipt"],
            previous_watch_receipt=first,
            as_of=NOW + timedelta(seconds=60),
            **{k: v for k, v in kw.items() if k != "as_of"})
        self.assertEqual(watch["status"], "alert", watch)
        return watch

    def plan(self, watch, **overrides):
        kwargs = {"authorize": True, "channel": "telegram",
                  "recipient_ref": "chat-998877-secret",
                  "chunk_chars": 256}
        kwargs.update(overrides)
        return plan_learned_recovery_audit_watch_delivery(
            watch, **kwargs)

    def execute(self, plan, watch, sender_fn, **overrides):
        kwargs = {"authorize": True, "sender": sender_fn,
                  "sender_kind": "host"}
        if "sender" in overrides:
            kwargs["sender"] = overrides.pop("sender")
        kwargs.update(overrides)
        return execute_learned_recovery_audit_watch_delivery(
            plan, watch, **kwargs)

    def test_host_sender_ack_all_chunks_ack_not_fixed(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        self.assertGreater(plan["chunk_count"], 1)
        seen = []

        def sender(text, index, count):
            seen.append((text, index, count))
            return {"ack_ref": f"ack-secret-{index}"}

        out = self.execute(plan, watch, sender)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["status"], "sender_acknowledged")
        self.assertEqual(out["proof_level"],
                         "sender_acknowledged")
        self.assertTrue(out["external_send_performed"])
        self.assertFalse(out["fixed"])
        self.assertFalse(out["resolved"])
        self.assertEqual(out["acknowledged_chunks"],
                         plan["chunk_count"])
        self.assertEqual(
            [i for _, i, _ in seen],
            list(range(plan["chunk_count"])))
        self.assertEqual(
            "".join(t for t, _, _ in seen),
            "".join(c["text"] for c in plan["chunks"]))
        blob = json.dumps(out)
        self.assertNotIn("ack-secret", blob)
        self.assertNotIn("chat-998877-secret", blob)
        self.assertEqual(out["ack_hashes"][0], hashlib.sha256(
            b"ack-secret-0").hexdigest()[:16])
        self.assertTrue(
            verify_learned_recovery_audit_watch_delivery_receipt(
                out, plan, watch)["ok"])

    def test_fixture_sender_never_live_proof(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        out = self.execute(plan, watch,
                           lambda *a: "fixture-ack",
                           sender_kind="fixture")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["status"], "fixture_delivered")
        self.assertEqual(out["proof_level"], "fixture")
        self.assertFalse(out["external_send_performed"])
        forged = dict(out, proof_level="sender_acknowledged",
                      external_send_performed=True)
        self.assertFalse(
            verify_learned_recovery_audit_watch_delivery_receipt(
                forged, plan, watch)["ok"])

    def test_strict_authorize_kind_and_sender(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        calls = []
        sender = lambda *a: calls.append(a) or "ack"  # noqa: E731
        for overrides, kind in (
                ({"authorize": "yes"}, "authorize_must_be_bool"),
                ({"authorize": 1}, "authorize_must_be_bool"),
                ({"authorize": False}, "delivery_not_authorized"),
                ({"sender_kind": "live"}, "unknown_sender_kind"),
                ({"sender_kind": None}, "unknown_sender_kind"),
                ({"sender": None}, "sender_not_callable")):
            out = self.execute(plan, watch, sender, **overrides)
            self.assertEqual(out["error_kind"], kind, overrides)
            self.assertFalse(out["external_send_performed"])
        self.assertEqual(calls, [])

    def test_tampered_plan_sender_never_called(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        calls = []
        for mutate in (
                lambda p: p.update(alert_count=0),
                lambda p: p.update(fixed=True),
                lambda p: p.update(channel="sms"),
                lambda p: p["chunks"][0].update(text="forged")):
            forged = copy.deepcopy(plan)
            mutate(forged)
            out = self.execute(
                forged, watch,
                lambda *a: calls.append(a) or "ack")
            self.assertEqual(out["error_kind"], "plan_tampered")
        self.assertEqual(calls, [])

    def test_sender_raise_partial_no_raw_error_echo(self):
        watch = self.alert_watch()
        plan = self.plan(watch)

        def sender(text, index, count):
            if index == 1:
                raise RuntimeError("boom hunter2-secret-value")
            return "ack-ok"

        out = self.execute(plan, watch, sender)
        self.assertFalse(out["ok"])
        self.assertEqual(out["status"], "partial")
        self.assertEqual(out["proof_level"], "encoded")
        self.assertEqual(out["error_kind"], "sender_raised")
        self.assertEqual(out["acknowledged_chunks"], 1)
        self.assertEqual(out["attempted_chunks"], 2)
        self.assertNotIn("hunter2-secret-value",
                         json.dumps(out))
        self.assertTrue(
            verify_learned_recovery_audit_watch_delivery_receipt(
                out, plan, watch)["ok"])

    def test_ack_shape_invalid_stops_no_echo(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        for ack in ({"ack_ref": "x", "token": "hunter2-secret"},
                    "", "x" * 513, 42, None):
            out = self.execute(plan, watch, lambda *a: ack)
            self.assertEqual(out["status"], "failed", ack)
            self.assertEqual(out["error_kind"],
                             "ack_shape_invalid")
            self.assertEqual(out["acknowledged_chunks"], 0)
            self.assertNotIn("hunter2-secret", json.dumps(out))

    def test_verify_tamper_matrix(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        out = self.execute(plan, watch, lambda *a: "ack-ok")
        for mutate in (
                lambda r: r.update(fixed=True),
                lambda r: r.update(resolved=True),
                lambda r: r.update(alert_count=0),
                lambda r: r.update(proof_level="received"),
                lambda r: r.update(
                    external_send_performed=False),
                lambda r: r.update(acknowledged_chunks=0),
                lambda r: r.update(receipt_id="0" * 64),
                lambda r: r.update(surprise=1)):
            forged = dict(out)
            mutate(forged)
            self.assertFalse(
                verify_learned_recovery_audit_watch_delivery_receipt(
                    forged, plan, watch)["ok"], forged)
        self.assertFalse(
            verify_learned_recovery_audit_watch_delivery_receipt(
                "nope", plan, watch)["ok"])

    def test_execute_writes_nothing(self):
        watch = self.alert_watch()
        plan = self.plan(watch)
        before = {n: open(os.path.join(self.dir, n), "rb").read()
                  for n in sorted(os.listdir(self.dir))}
        self.execute(plan, watch, lambda *a: "ack-ok")
        after = {n: open(os.path.join(self.dir, n), "rb").read()
                 for n in sorted(os.listdir(self.dir))}
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
