"""Plain-word watch delivery plan tests (PR133 successor).

Verified watch receipt -> strict authorize + channel
allowlist + hashed recipient + digest-only chunked plan,
proof encoded, no external send. Real scratch-filesystem
persist/snapshot/diagnose/recover/watch chain.
"""
import copy
import hashlib
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from nomorals.tools.plain_word import (
    diagnose_learned_store, learned_store_fingerprint,
    persist_learned_store,
    plan_learned_recovery_audit_watch_delivery,
    recover_learned_store,
    render_learned_recovery_audit_watch_digest,
    snapshot_learned_store,
    verify_learned_recovery_audit_watch_delivery,
    watch_learned_recovery_audit)
from tests.test_plain_word_learned_audit import entry

NOW = datetime.now(timezone.utc).replace(
    microsecond=0) + timedelta(hours=1)


class WatchDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="learned-watch-deliv-")
        self.path = os.path.join(self.dir, "learned.json")
        self.backup = os.path.join(self.dir, "backup.json")
        self.store = [entry()]
        self.fp = learned_store_fingerprint(self.store)

    def chain(self):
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
        self.assertEqual(snap["status"], "snapshot_created")
        diag = diagnose_learned_store(self.path)
        with open(self.path, "wb") as fh:
            fh.write(b'{"schema": torn')
        rec = recover_learned_store(
            self.path, backup_path=self.backup, authorize=True,
            dry_run=False,
            approval={"approved": True,
                      "approver": "host-brain",
                      "source_fingerprint": self.fp})
        self.assertEqual(rec["status"], "recovered", rec)
        return diag, snap, rec

    def watch(self, **kw):
        kw.setdefault("backup_path", self.backup)
        kw.setdefault("as_of", NOW)
        kw.setdefault("spec", {"max_backup_age_seconds": 86400})
        return watch_learned_recovery_audit(self.path, **kw)

    def listing(self):
        out = {}
        for name in sorted(os.listdir(self.dir)):
            full = os.path.join(self.dir, name)
            if os.path.isfile(full) and not os.path.islink(full):
                with open(full, "rb") as fh:
                    out[name] = fh.read()
        return out

    def alert_watch(self):
        diag, snap, rec = self.chain()
        first = self.watch(diagnose_receipt=diag,
                           snapshot_receipt=snap,
                           recovery_receipt=rec)
        with open(self.path, "wb") as fh:
            fh.write(b'{"schema": torn')
        out = self.watch(
            previous_audit_receipt=first[
                "current_audit_receipt"],
            previous_watch_receipt=first,
            diagnose_receipt=diag, snapshot_receipt=snap,
            recovery_receipt=rec,
            as_of=NOW + timedelta(seconds=60))
        self.assertEqual(out["status"], "alert", out)
        return out

    def plan(self, watch, **overrides):
        kwargs = {"authorize": True, "channel": "telegram",
                  "recipient_ref": "chat-998877-secret"}
        kwargs.update(overrides)
        return plan_learned_recovery_audit_watch_delivery(
            watch, **kwargs)

    def test_alert_plan_hashed_recipient_digest_only(self):
        watch = self.alert_watch()
        before = self.listing()
        out = self.plan(watch)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["status"], "planned")
        self.assertEqual(out["proof_level"], "encoded")
        self.assertFalse(out["external_send_performed"])
        self.assertFalse(out["fixed"])
        self.assertEqual(
            out["recipient_hash"],
            hashlib.sha256(b"chat-998877-secret")
            .hexdigest()[:16])
        blob = json.dumps(out)
        self.assertNotIn("chat-998877-secret", blob)
        self.assertNotIn(self.path, blob)
        payload = "".join(c["text"] for c in out["chunks"])
        self.assertEqual(
            payload,
            render_learned_recovery_audit_watch_digest(watch))
        self.assertEqual(self.listing(), before)
        checked = verify_learned_recovery_audit_watch_delivery(
            out, watch)
        self.assertTrue(checked["ok"], checked)

    def test_strict_authorize_and_channel(self):
        watch = self.alert_watch()
        for bad, kind in ((False, "delivery_not_authorized"),
                          (1, "authorize_must_be_bool"),
                          ("true", "authorize_must_be_bool")):
            out = self.plan(watch, authorize=bad)
            self.assertEqual(out["error_kind"], kind)
            self.assertFalse(out["external_send_performed"])
        out = self.plan(watch, channel="sms-pigeon")
        self.assertEqual(out["error_kind"], "unknown_channel")
        self.assertNotIn("sms-pigeon", json.dumps(out))
        for channel in ("telegram", "whatsapp", "http",
                        "file", "digest"):
            self.assertTrue(
                self.plan(watch, channel=channel)["ok"], channel)

    def test_recipient_and_chunk_caps_refuse_named(self):
        watch = self.alert_watch()
        for bad in ("", "  ", None, 42, "x" * 513):
            self.assertEqual(
                self.plan(watch, recipient_ref=bad)["error_kind"],
                "recipient_ref_invalid", bad)
        self.assertEqual(
            self.plan(watch, chunk_chars=8)["error_kind"],
            "chunk_cap_below_minimum")
        self.assertEqual(
            self.plan(watch, chunk_chars=1001)["error_kind"],
            "chunk_cap_exceeded")
        self.assertEqual(
            self.plan(watch, chunk_chars=True)["error_kind"],
            "chunk_chars_not_int")
        self.assertEqual(
            self.plan(watch, chunk_chars=16)["error_kind"],
            "chunk_count_cap_exceeded")

    def test_status_gate_and_deliver_statuses(self):
        diag, snap, rec = self.chain()
        baseline = self.watch(diagnose_receipt=diag,
                              snapshot_receipt=snap,
                              recovery_receipt=rec)
        self.assertEqual(baseline["status"], "baseline")
        out = self.plan(baseline)
        self.assertEqual(
            out["error_kind"], "watch_status_not_deliverable")
        self.assertTrue(self.plan(
            baseline, deliver_statuses=("baseline",))["ok"])
        for bad in ((), ("alert", "alert"), ("bogus",),
                    "alert"):
            self.assertEqual(
                self.plan(baseline,
                          deliver_statuses=bad)["error_kind"],
                "deliver_statuses_invalid", bad)

    def test_tampered_watch_refused_no_payload(self):
        watch = self.alert_watch()
        forged = copy.deepcopy(watch)
        forged["status"] = "no_change"
        forged["alert_count"] = 0
        out = self.plan(forged, deliver_statuses=("no_change",))
        self.assertEqual(
            out["error_kind"], "watch_receipt_tampered")
        self.assertNotIn("chunks", out)

    def test_verify_tamper_matrix(self):
        watch = self.alert_watch()
        out = self.plan(watch)
        for mutate in (
                lambda r: r.update(proof_level="received"),
                lambda r: r.update(fixed=True),
                lambda r: r.update(resolved=True),
                lambda r: r.update(
                    external_send_performed=True),
                lambda r: r.update(alert_count=0),
                lambda r: r.update(delivery_id="0" * 64),
                lambda r: r.update(surprise="x"),
                lambda r: r["chunks"][0].update(
                    text=r["chunks"][0]["text"] + "x")):
            forged = copy.deepcopy(out)
            mutate(forged)
            self.assertFalse(
                verify_learned_recovery_audit_watch_delivery(
                    forged, watch)["ok"], forged)
        self.assertFalse(
            verify_learned_recovery_audit_watch_delivery(
                "nope", watch)["ok"])

    def test_chunking_rejoins_and_hashes(self):
        watch = self.alert_watch()
        out = self.plan(watch, chunk_chars=200)
        self.assertGreater(out["chunk_count"], 1)
        self.assertEqual(
            [c["index"] for c in out["chunks"]],
            list(range(out["chunk_count"])))
        for chunk in out["chunks"]:
            self.assertLessEqual(len(chunk["text"]), 200)
            self.assertEqual(
                chunk["chunk_hash"],
                hashlib.sha256(chunk["text"].encode())
                .hexdigest()[:16])

    def test_deterministic_plan_id(self):
        watch = self.alert_watch()
        self.assertEqual(self.plan(watch), self.plan(watch))
        other = self.plan(watch, recipient_ref="other-chat")
        self.assertNotEqual(
            other["delivery_id"],
            self.plan(watch)["delivery_id"])



if __name__ == "__main__":
    unittest.main()
