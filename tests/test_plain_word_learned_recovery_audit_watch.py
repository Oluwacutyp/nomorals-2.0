"""Plain-word learned recovery audit watch (PR124 successor).

Real filesystem proof in a scratch dir: caller-owned previous
audit receipt hash-verified, read-only current audit, closed
event vocabulary, receipt-only delivery. Local filesystem
evidence only — not a production host claim.
"""
import copy
import json
import os
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone

from nomorals.tools.plain_word import (
    audit_learned_recovery, diagnose_learned_store,
    learned_store_fingerprint, persist_learned_store,
    plain_word, recover_learned_store,
    render_learned_recovery_audit_watch_digest,
    snapshot_learned_store,
    verify_learned_recovery_audit_watch_receipt,
    watch_learned_recovery_audit)
from tests.test_plain_word_learned_audit import entry

NOW = datetime.now(timezone.utc).replace(
    microsecond=0) + timedelta(hours=1)


class LearnedRecoveryAuditWatchTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="learned-watch-")
        self.path = os.path.join(self.dir, "learned.json")
        self.backup = os.path.join(self.dir, "backup.json")
        self.store = [entry()]
        self.fp = learned_store_fingerprint(self.store)

    def persist(self, store=None, path=None):
        store = self.store if store is None else store
        out = persist_learned_store(
            store, path or self.path, authorize=True,
            dry_run=False,
            approval={"approved": True,
                      "approver": "host-brain",
                      "store_fingerprint":
                          learned_store_fingerprint(store)})
        self.assertEqual(out["status"], "persisted", out)
        return out

    def chain(self):
        self.persist()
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

    def clean_audit(self, diag, snap, rec, **kw):
        kw.setdefault("backup_path", self.backup)
        kw.setdefault("diagnose_receipt", diag)
        kw.setdefault("snapshot_receipt", snap)
        kw.setdefault("recovery_receipt", rec)
        kw.setdefault("as_of", NOW.timestamp())
        kw.setdefault("max_backup_age_seconds", 86400)
        out = audit_learned_recovery(self.path, **kw)
        self.assertEqual(out["status"], "clean", out)
        return out

    def kinds(self, out):
        return [e["kind"] for e in out["events"]]

    def listing(self):
        out = {}
        for name in sorted(os.listdir(self.dir)):
            full = os.path.join(self.dir, name)
            if os.path.isfile(full) and not os.path.islink(full):
                with open(full, "rb") as fh:
                    out[name] = fh.read()
        return out

    def test_baseline_clean_chain_writes_nothing(self):
        diag, snap, rec = self.chain()
        before = self.listing()
        out = self.watch(diagnose_receipt=diag,
                         snapshot_receipt=snap,
                         recovery_receipt=rec)
        self.assertEqual(out["status"], "baseline", out)
        self.assertTrue(out["ok"])
        self.assertEqual(self.kinds(out),
                         ["baseline_established"])
        self.assertEqual(
            out["delivery"],
            "receipt_only_no_external_send")
        self.assertFalse(out["external_send_performed"])
        self.assertFalse(out["writes_performed"])
        self.assertTrue(out["caller_owned_state"])
        self.assertEqual(self.listing(), before)
        self.assertNotIn(self.path, json.dumps(out))
        self.assertNotIn("text.summary", json.dumps(out))
        checked = verify_learned_recovery_audit_watch_receipt(
            out, path=self.path, backup_path=self.backup)
        self.assertTrue(checked["ok"], checked)

    def test_no_change_with_verified_chain(self):
        diag, snap, rec = self.chain()
        first = self.watch(diagnose_receipt=diag,
                           snapshot_receipt=snap,
                           recovery_receipt=rec)
        second = self.watch(
            previous_audit_receipt=first[
                "current_audit_receipt"],
            previous_watch_receipt=first,
            diagnose_receipt=diag, snapshot_receipt=snap,
            recovery_receipt=rec,
            as_of=NOW + timedelta(seconds=60))
        self.assertEqual(second["status"], "no_change", second)
        self.assertEqual(self.kinds(second), ["no_change"])
        self.assertEqual(second["chain_state"], "verified")
        self.assertEqual(second["previous_watch_id"],
                         first["watch_id"])
        self.assertTrue(
            verify_learned_recovery_audit_watch_receipt(
                second)["ok"])

    def test_status_changed_new_finding_audit_failed(self):
        diag, snap, rec = self.chain()
        previous = self.clean_audit(diag, snap, rec)
        with open(self.path, "wb") as fh:
            fh.write(b'{"schema": torn again')
        out = self.watch(previous_audit_receipt=previous,
                         diagnose_receipt=diag,
                         snapshot_receipt=snap,
                         recovery_receipt=rec,
                         as_of=NOW + timedelta(seconds=60))
        self.assertEqual(out["status"], "alert", out)
        self.assertFalse(out["ok"])
        kinds = self.kinds(out)
        self.assertIn("status_changed", kinds)
        self.assertIn("new_finding", kinds)
        self.assertIn("audit_failed", kinds)
        changed = [e for e in out["events"]
                   if e["kind"] == "status_changed"][0]
        self.assertEqual(
            (changed["from_status"], changed["to_status"]),
            ("clean", "failed"))
        self.assertTrue(changed["alert"])
        finding_kinds = {e["finding_kind"]
                         for e in out["events"]
                         if e["kind"] == "new_finding"}
        self.assertIn("store_corrupt", finding_kinds)
        self.assertTrue(
            verify_learned_recovery_audit_watch_receipt(
                out)["ok"])

    def test_finding_resolved_and_improvement(self):
        diag, snap, rec = self.chain()
        with open(self.path, "wb") as fh:
            fh.write(b"torn")
        bad = audit_learned_recovery(
            self.path, backup_path=self.backup,
            diagnose_receipt=diag, snapshot_receipt=snap,
            recovery_receipt=rec, as_of=NOW.timestamp(),
            max_backup_age_seconds=86400)
        self.assertEqual(bad["status"], "failed")
        recovered = recover_learned_store(
            self.path, backup_path=self.backup, authorize=True,
            dry_run=False,
            approval={"approved": True,
                      "approver": "host-brain",
                      "source_fingerprint": self.fp})
        self.assertEqual(recovered["status"], "recovered")
        out = self.watch(previous_audit_receipt=bad,
                         diagnose_receipt=diag,
                         snapshot_receipt=snap,
                         recovery_receipt=recovered,
                         as_of=NOW + timedelta(seconds=60))
        self.assertIn("finding_resolved", self.kinds(out))
        changed = [e for e in out["events"]
                   if e["kind"] == "status_changed"][0]
        self.assertEqual(changed["to_status"], "clean")
        self.assertFalse(changed["alert"])
        self.assertNotEqual(out["status"], "alert", out)

    def test_previous_audit_tamper_refused(self):
        diag, snap, rec = self.chain()
        previous = self.clean_audit(diag, snap, rec)
        for mutate in (
                lambda r: r.update(status="failed"),
                lambda r: r["findings"].append({
                    "kind": "store_tampered",
                    "severity": "info", "subject": "store"}),
                lambda r: r.update(audit_id="0" * 64)):
            forged = copy.deepcopy(previous)
            mutate(forged)
            out = self.watch(previous_audit_receipt=forged)
            self.assertEqual(out["status"], "refused", out)
            self.assertEqual(out["refusal_reasons"],
                             ["previous_audit_tampered"])
            self.assertIsNone(out["current_audit_receipt"])
            self.assertEqual(self.kinds(out), ["audit_failed"])
            self.assertTrue(
                verify_learned_recovery_audit_watch_receipt(
                    out)["ok"])

    def test_previous_watch_tamper_and_chain_break(self):
        diag, snap, rec = self.chain()
        first = self.watch(diagnose_receipt=diag,
                           snapshot_receipt=snap,
                           recovery_receipt=rec)
        forged = copy.deepcopy(first)
        forged["status"] = "no_change"
        out = self.watch(
            previous_audit_receipt=first[
                "current_audit_receipt"],
            previous_watch_receipt=forged)
        self.assertEqual(out["status"], "refused")
        self.assertIn("previous_watch_tampered",
                      out["refusal_reasons"])
        other = self.clean_audit(
            diag, snap, rec,
            as_of=(NOW + timedelta(seconds=30)).timestamp())
        broken = self.watch(previous_audit_receipt=other,
                            previous_watch_receipt=first,
                            diagnose_receipt=diag,
                            snapshot_receipt=snap,
                            recovery_receipt=rec,
                            as_of=NOW + timedelta(seconds=60))
        self.assertIn("receipt_chain_break",
                      self.kinds(broken))
        self.assertEqual(broken["chain_state"], "broken")
        self.assertEqual(broken["status"], "alert")

    def test_path_binding_mismatch_refused(self):
        diag, snap, rec = self.chain()
        previous = self.clean_audit(diag, snap, rec)
        other_path = os.path.join(self.dir, "other.json")
        self.persist(path=other_path)
        out = watch_learned_recovery_audit(
            other_path, backup_path=self.backup,
            previous_audit_receipt=previous, as_of=NOW,
            spec={"max_backup_age_seconds": 86400})
        self.assertEqual(out["status"], "refused", out)
        self.assertEqual(self.kinds(out),
                         ["receipt_chain_break"])
        self.assertEqual(out["events"][0]["detail"],
                         "path_binding_mismatch")
        self.assertNotIn(other_path, json.dumps(out))

    def test_backup_stale_bound_and_repeat_suppression(self):
        diag, snap, rec = self.chain()
        mtime = os.stat(self.backup).st_mtime
        stale_at = datetime.fromtimestamp(
            mtime + 7200, tz=timezone.utc)
        spec = {"max_backup_age_seconds": 3600}
        first = self.watch(spec=spec, as_of=stale_at,
                           diagnose_receipt=diag,
                           snapshot_receipt=snap,
                           recovery_receipt=rec)
        self.assertIn("backup_stale", self.kinds(first))
        stale = [e for e in first["events"]
                 if e["kind"] == "backup_stale"][0]
        self.assertIn(stale["age_seconds"], (7199, 7200))
        self.assertEqual(stale["bound_seconds"], 3600)
        self.assertTrue(stale["alert"])
        second = self.watch(
            spec=spec, as_of=stale_at + timedelta(seconds=60),
            previous_audit_receipt=first[
                "current_audit_receipt"],
            previous_watch_receipt=first,
            diagnose_receipt=diag, snapshot_receipt=snap,
            recovery_receipt=rec)
        self.assertNotIn("backup_stale", self.kinds(second))
        repeated = self.watch(
            spec=dict(spec, repeat_alerts=True),
            as_of=stale_at + timedelta(seconds=120),
            previous_audit_receipt=first[
                "current_audit_receipt"],
            diagnose_receipt=diag, snapshot_receipt=snap,
            recovery_receipt=rec)
        self.assertIn("backup_stale", self.kinds(repeated))

    def test_quarantine_age_and_count_bounds(self):
        diag, snap, rec = self.chain()
        names = [n for n in os.listdir(self.dir)
                 if ".quarantine-" in n]
        self.assertEqual(len(names), 1)
        qpath = os.path.join(self.dir, names[0])
        old = NOW.timestamp() - 7200
        os.utime(qpath, (old, old))
        out = self.watch(
            spec={"max_backup_age_seconds": 86400,
                  "max_quarantine_age_seconds": 3600,
                  "max_quarantine_count": 0},
            diagnose_receipt=diag, snapshot_receipt=snap,
            recovery_receipt=rec)
        details = {e["detail"] for e in out["events"]
                   if e["kind"] == "quarantine_changed"}
        self.assertEqual(details, {
            "quarantine_age_bound_exceeded",
            "quarantine_count_bound_exceeded"})
        self.assertEqual(out["status"], "alert")
        self.assertEqual(
            out["quarantine_age"]["oldest_age_seconds"], 7200)
        self.assertNotIn(names[0], json.dumps(out))
        self.assertTrue(
            verify_learned_recovery_audit_watch_receipt(
                out)["ok"])

    def test_quarantine_changed_between_audits(self):
        self.persist()
        snapshot_learned_store(self.path, self.backup,
                               authorize=True, dry_run=False)
        previous = audit_learned_recovery(
            self.path, backup_path=self.backup,
            as_of=NOW.timestamp(),
            max_backup_age_seconds=86400)
        with open(self.path, "wb") as fh:
            fh.write(b"torn")
        recover_learned_store(
            self.path, backup_path=self.backup, authorize=True,
            dry_run=False,
            approval={"approved": True,
                      "approver": "host-brain",
                      "source_fingerprint": self.fp})
        out = self.watch(previous_audit_receipt=previous,
                         as_of=NOW + timedelta(seconds=60))
        details = {e["detail"] for e in out["events"]
                   if e["kind"] == "quarantine_changed"}
        self.assertIn("quarantine_count_changed", details)

    def test_fingerprint_drift_and_expected_mismatch(self):
        diag, snap, rec = self.chain()
        previous = self.clean_audit(diag, snap, rec)
        other_store = [entry(learned_id="learned-2",
                             successes=4)]
        self.persist(store=other_store)
        out = self.watch(previous_audit_receipt=previous,
                         as_of=NOW + timedelta(seconds=60))
        drift = [e for e in out["events"]
                 if e["kind"] == "drift_detected"]
        self.assertTrue(any(
            e["detail"] == "store_fingerprint_changed"
            and e["alert"] for e in drift), out["events"])
        expected = self.watch(
            spec={"max_backup_age_seconds": 86400,
                  "expected_store_fingerprint": self.fp},
            as_of=NOW + timedelta(seconds=120))
        self.assertTrue(any(
            e["detail"]
            == "expected_store_fingerprint_mismatch"
            for e in expected["events"]))
        self.assertEqual(expected["status"], "alert")
        quiet = self.watch(
            spec={"max_backup_age_seconds": 86400,
                  "alert_on_fingerprint_drift": False},
            previous_audit_receipt=previous,
            as_of=NOW + timedelta(seconds=180))
        drift = [e for e in quiet["events"]
                 if e["kind"] == "drift_detected"]
        self.assertTrue(drift)
        self.assertFalse(any(e["alert"] for e in drift))

    def test_tz_aware_times_required(self):
        self.chain()
        for bad in (datetime(2026, 12, 25, 12, 0),
                    "2026-12-25T12:00:00",
                    NOW.timestamp(), 12345, True):
            out = self.watch(as_of=bad)
            self.assertEqual(out["status"], "refused", bad)
            self.assertIn("as_of_timezone_required",
                          out["refusal_reasons"])
        out = self.watch(as_of=NOW.astimezone(
            timezone(timedelta(hours=2))).isoformat())
        self.assertNotEqual(out["status"], "refused", out)
        self.assertEqual(out["as_of_epoch"],
                         int(NOW.timestamp()))

    def test_spec_validation_and_caps_refuse_named(self):
        self.chain()
        cases = [
            ({"nope": 1}, "spec_unknown_key"),
            ({"max_backup_age_seconds": -1}, "spec_invalid"),
            ({"max_backup_age_seconds": 10 ** 12},
             "spec_cap_exceeded"),
            ({"max_quarantine_count": 999},
             "spec_cap_exceeded"),
            ({"max_events": 9999}, "spec_cap_exceeded"),
            ({"alert_finding_severities": ["loud"]},
             "spec_invalid"),
            ({"alert_status_transitions": ["clean->clean"]},
             "spec_invalid"),
            ({"expected_store_fingerprint": "xyz"},
             "spec_invalid"),
            ({"require_previous": True},
             "previous_audit_missing_required"),
            ("not-a-spec", "spec_invalid")]
        for spec, reason in cases:
            out = self.watch(spec=spec)
            self.assertEqual(out["status"], "refused", spec)
            self.assertIn(reason, out["refusal_reasons"], spec)
            self.assertTrue(
                verify_learned_recovery_audit_watch_receipt(
                    out)["ok"], spec)

    def test_events_cap_refuses_named(self):
        diag, snap, rec = self.chain()
        previous = self.clean_audit(diag, snap, rec)
        with open(self.path, "wb") as fh:
            fh.write(b"torn")
        out = self.watch(
            spec={"max_backup_age_seconds": 86400,
                  "max_events": 1},
            previous_audit_receipt=previous,
            diagnose_receipt=diag, snapshot_receipt=snap,
            recovery_receipt=rec,
            as_of=NOW + timedelta(seconds=60))
        self.assertEqual(out["status"], "refused", out)
        self.assertEqual(out["refusal_reasons"],
                         ["events_cap_exceeded"])
        self.assertGreater(out["would_be_event_count"], 1)
        self.assertTrue(
            verify_learned_recovery_audit_watch_receipt(
                out)["ok"])

    def test_audit_time_regression_is_chain_break(self):
        diag, snap, rec = self.chain()
        previous = self.clean_audit(
            diag, snap, rec,
            as_of=(NOW + timedelta(hours=2)).timestamp())
        out = self.watch(previous_audit_receipt=previous,
                         diagnose_receipt=diag,
                         snapshot_receipt=snap,
                         recovery_receipt=rec, as_of=NOW)
        self.assertIn("receipt_chain_break", self.kinds(out))
        self.assertTrue(any(
            e["detail"] == "audit_time_regressed"
            for e in out["events"]))

    def test_baseline_failed_audit_alerts(self):
        self.persist()
        snapshot_learned_store(self.path, self.backup,
                               authorize=True, dry_run=False)
        with open(self.path, "wb") as fh:
            fh.write(b"torn")
        out = self.watch()
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("baseline_established", self.kinds(out))
        self.assertIn("audit_failed", self.kinds(out))
        self.assertIn("new_finding", self.kinds(out))

    def test_verify_tamper_matrix(self):
        diag, snap, rec = self.chain()
        out = self.watch(diagnose_receipt=diag,
                         snapshot_receipt=snap,
                         recovery_receipt=rec)
        mutations = [
            lambda r: r.update(status="no_change"),
            lambda r: r.update(ok=False),
            lambda r: r.update(external_send_performed=True),
            lambda r: r.update(delivery="sent"),
            lambda r: r["events"].append({
                "kind": "no_change", "severity": "info",
                "subject": "audit", "detail": None,
                "alert": False, "from_status": None,
                "to_status": None, "count": None,
                "age_seconds": None, "bound_seconds": None,
                "hash": None, "finding_kind": None}),
            lambda r: r["spec"].update(
                max_backup_age_seconds=1),
            lambda r: r.update(alert_count=9),
            lambda r: r.update(watch_id="0" * 64),
            lambda r: r.update(path=self.path),
            lambda r: r["current_summary"].update(
                status="failed")]
        for mutate in mutations:
            forged = copy.deepcopy(out)
            mutate(forged)
            checked = \
                verify_learned_recovery_audit_watch_receipt(
                    forged)
            self.assertFalse(checked["ok"], mutate)

    def test_verify_drift_since_watch(self):
        diag, snap, rec = self.chain()
        out = self.watch(diagnose_receipt=diag,
                         snapshot_receipt=snap,
                         recovery_receipt=rec)
        self.persist(store=[entry(learned_id="learned-9",
                                  successes=9)])
        checked = verify_learned_recovery_audit_watch_receipt(
            out, path=self.path, backup_path=self.backup)
        self.assertFalse(checked["ok"])
        self.assertTrue(any("drifted" in f
                            for f in checked["findings"]),
                        checked)

    def test_digest_forged_fields_no_echo(self):
        forged = {
            "status": self.path, "watch_id": self.path,
            "spec_hash": "x", "delivery": self.path,
            "events": [{"kind": self.path,
                        "severity": "critical",
                        "subject": self.path,
                        "detail": self.path, "alert": True,
                        "count": 1, "hash": self.path,
                        "finding_kind": self.path}]}
        digest = render_learned_recovery_audit_watch_digest(
            forged)
        self.assertNotIn(self.path, digest)
        self.assertIn("unknown", digest)

    def test_tool_surface_unchanged(self):
        out = plain_word(action="status")
        self.assertTrue(out["ok"])
        bad = plain_word(action="learned_recovery_watch",
                         text="watch the store")
        self.assertFalse(bad["ok"])


if __name__ == "__main__":
    unittest.main()
