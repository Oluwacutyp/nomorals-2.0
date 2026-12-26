"""Plain-word recovery delivery audit + audit-watch tests.

Read-only delivery audit + audit-watch over the PR617
audit-watch delivery receipts: hash recomputation,
completeness incl. ack_replay_present/
ack_replay_receipts_total and unattempted_chunks
carried/re-derived as predecessor, plus
acknowledged_chunk_gap_present/
acknowledged_chunk_gap_total re-derived from
verified receipts (chunk_count minus
acknowledged_chunks, unknown never counted or
zero-filled) with sealed strict-bool
require_no_acknowledged_chunk_gap_delivery
threshold (nack/partial/retry_exhausted/
cooldown_violation/ack_replay/unattempted fields
likewise still carried; cooldown suppression is
plan refusal, never receipt-claimed), dedupe/
cooldown/ack-replay, fixture-as-live/ack-as-fixed
critical, secret refusal no echo, caps refuse
named, closed findings/events, verify re-derives,
receipt-only, library-only sealed spec, fixture
!= live, ack != fixed. Stacked PR617.
"""
import copy
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from nomorals.tools.plain_word import (
    audit_learned_recovery_audit_watch_delivery_audit_watch_delivery,
    diagnose_learned_store,
    execute_learned_recovery_audit_watch_delivery,
    execute_learned_recovery_audit_watch_delivery_audit_watch_delivery,
    execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    learned_store_fingerprint, persist_learned_store,
    plan_learned_recovery_audit_watch_delivery,
    plan_learned_recovery_audit_watch_delivery_audit_watch_delivery,
    plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    recover_learned_store,
    render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest,
    snapshot_learned_store,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt,
    watch_learned_recovery_audit,
    watch_learned_recovery_audit_watch_delivery_audit,
    watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit,
    audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch,
    plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt,
    learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec,
    audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch,
    learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec,
    render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest,
    plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt,
    learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec,
    audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch,
    learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec,
    render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest,
    plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt,
    learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec,
    audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch,
    learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec,
    render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest,
    plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt,
    learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec,
    audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch,
    learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec,
    plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt,
    learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec,
    render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest,
    audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch,
    learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec,
    plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt,
    learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec,
    render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest,
    audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch,
    learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec,
    plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt,
    learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec,
    render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest,
    audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch,
    learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec,
    render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest,
    render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest,
    plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt,
    learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec,
    audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch,
    learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec,
    plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt,
    learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec,
    audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch,
    learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec,
)
from tests.test_plain_word_learned_audit import entry

NOW = datetime.now(timezone.utc).replace(
    microsecond=0) + timedelta(hours=1)


class RecoveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(
            prefix="learned-watch-delivery-audit-watch-delivery-")
        self.path = os.path.join(self.dir, "learned.json")
        self.backup = os.path.join(self.dir, "backup.json")
        self.store = [entry()]
        self.fp = learned_store_fingerprint(self.store)
        self._chain = None

    def chain(self):
        if self._chain is not None:
            return self._chain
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
            self.path, backup_path=self.backup,
            authorize=True, dry_run=False,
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
        plan = plan_learned_recovery_audit_watch_delivery(
            watch, authorize=True, channel="telegram",
            recipient_ref="ops-secret-recipient",
            chunk_chars=256)
        watch2 = watch_learned_recovery_audit_watch_delivery_audit(
            None, [], plan, watch)
        self.assertEqual(watch2["status"], "alert", watch2)
        plan2 = plan_learned_recovery_audit_watch_delivery_audit_watch_delivery(
            watch2, authorize=True, channel="digest",
            recipient_ref="ops-secret-recipient",
            chunk_chars=128, now=10000.0)
        receipt2 = execute_learned_recovery_audit_watch_delivery_audit_watch_delivery(
            plan2, watch2, authorize=True,
            sender=lambda t, i, c: "ack", sender_kind="host",
            now=10000.0)
        self.assertEqual(receipt2["status"],
                         "sender_acknowledged", receipt2)
        self._chain = (watch2, plan2, receipt2)
        return self._chain

    def audit_watch_alert(self):
        watch, plan, _r = self.chain()
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit(
            None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch_changed(self):
        watch, plan, receipt = self.chain()
        prev = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery(
            [], plan, watch)
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch_quiet(self):
        watch, plan, receipt = self.chain()
        changed = self.audit_watch_changed()
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan2(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
            watch, previous, **kwargs)

    def execute2(self, plan, watch, sender, kind="host"):
        return execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=10000.0)


    def execute3(self, plan, watch, sender, kind="host",
                 now=10000.0):
        return execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
            plan, watch, authorize=True, sender=sender,
            sender_kind=kind, now=now)

    def chain3(self):
        watch = self.audit_watch_alert()
        plan = self.plan2(watch)
        receipt = self.execute3(
            plan, watch, lambda t, i, c: "ack")
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch2_alert(self):
        watch, plan, _r = self.chain3()
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        return out

    def audit_watch2_changed(self):
        watch, plan, receipt = self.chain3()
        prev = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([], plan, watch)
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch2_quiet(self):
        watch, plan, receipt = self.chain3()
        changed = self.audit_watch2_changed()
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(changed["current_audit"],
                        [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan3(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(watch, previous, **kwargs)

    def execute4(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch, authorize=authorize,
                           sender=sender, sender_kind=kind,
                           now=now)


    def clean_chain(self):
        watch = self.audit_watch2_alert()
        plan = self.plan3(watch)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute4(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch3_alert(self):
        watch, plan, _r = self.clean_chain()
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_dead_letter",
                      out["thresholds"])
        return out

    def audit_watch3_changed(self):
        watch, plan, receipt = self.clean_chain()
        prev = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([], plan, watch)
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch3_quiet(self):
        watch, plan, receipt = self.clean_chain()
        changed = self.audit_watch3_changed()
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(changed["current_audit"],
                         [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan4(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(watch, previous, **kwargs)

    def execute5(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch, authorize=authorize,
                        sender=sender, sender_kind=kind,
                        now=now)


    def delivery_chain(self, **plan_overrides):
        watch = self.audit_watch3_alert()
        plan = self.plan4(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute5(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch4_alert(self):
        watch, plan, _r = self.delivery_chain()
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_retry_attempts",
                      out["thresholds"])
        return out

    def audit_watch4_changed(self):
        watch, plan, receipt = self.delivery_chain()
        prev = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([], plan, watch)
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch4_quiet(self):
        watch, plan, receipt = self.delivery_chain()
        changed = self.audit_watch4_changed()
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            changed["current_audit"], [receipt],
            plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan5(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
            watch, previous, **kwargs)

    def execute6(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain2(self, **plan_overrides):
        watch = self.audit_watch4_alert()
        plan = self.plan5(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute6(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch5_alert(self):
        watch, plan, _r = self.delivery_chain2()
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_fixture_delivery",
                      out["thresholds"])
        return out

    def audit_watch5_changed(self):
        watch, plan, receipt = self.delivery_chain2()
        prev = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([], plan, watch)
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch5_quiet(self):
        watch, plan, receipt = self.delivery_chain2()
        changed = self.audit_watch5_changed()
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan6(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(watch, previous, **kwargs)

    def execute7(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain3(self, **plan_overrides):
        watch = self.audit_watch5_alert()
        plan = self.plan6(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute7(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch6_alert(self):
        watch, plan, _r = self.delivery_chain3()
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_nack_delivery",
                      out["thresholds"])
        self.assertEqual(
            out["current_audit"]["nack_receipts_total"], 0)
        return out

    def audit_watch6_changed(self):
        watch, plan, receipt = self.delivery_chain3()
        prev = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([], plan, watch)
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch6_quiet(self):
        watch, plan, receipt = self.delivery_chain3()
        changed = self.audit_watch6_changed()
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan7(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(watch, previous, **kwargs)

    def execute8(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain4(self, **plan_overrides):
        watch = self.audit_watch6_alert()
        plan = self.plan7(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute8(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch7_alert(self):
        watch, plan, _r = self.delivery_chain4()
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_partial_delivery",
                      out["thresholds"])
        self.assertEqual(
            out["current_audit"]["partial_receipts_total"], 0)
        return out

    def audit_watch7_changed(self):
        watch, plan, receipt = self.delivery_chain4()
        prev = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([], plan, watch)
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch7_quiet(self):
        watch, plan, receipt = self.delivery_chain4()
        changed = self.audit_watch7_changed()
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan8(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=128, now=10000.0)
        kwargs.update(overrides)
        return plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(watch, previous, **kwargs)

    def execute9(self, plan, watch, sender, kind="host",
                 now=10000.0, authorize=True):
        return execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain5(self, **plan_overrides):
        watch = self.audit_watch7_alert()
        plan = self.plan8(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute9(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch8_alert(self):
        watch, plan, _r = self.delivery_chain5()
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn(
            "require_no_retry_exhausted_delivery",
            out["thresholds"])
        self.assertEqual(
            out["current_audit"][
                "retry_exhausted_receipts_total"], 0)
        return out

    def audit_watch8_changed(self):
        watch, plan, receipt = self.delivery_chain5()
        prev = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([], plan, watch)
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch8_quiet(self):
        watch, plan, receipt = self.delivery_chain5()
        changed = self.audit_watch8_changed()
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def plan9(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=160, now=10000.0)
        kwargs.update(overrides)
        return plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(watch, previous, **kwargs)

    def execute10(self, plan, watch, sender, kind="host",
                  now=10000.0, authorize=True):
        return execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain6(self, **plan_overrides):
        watch = self.audit_watch8_alert()
        plan = self.plan9(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute10(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch9_alert(self):
        watch, plan, _r = self.delivery_chain6()
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn(
            "require_no_cooldown_violation_delivery",
            out["thresholds"])
        self.assertEqual(
            out["current_audit"][
                "cooldown_violation_pairs_total"], 0)
        return out

    def audit_watch9_changed(self):
        watch, plan, receipt = self.delivery_chain6()
        prev = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([], plan, watch)
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch9_quiet(self):
        watch, plan, receipt = self.delivery_chain6()
        changed = self.audit_watch9_changed()
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def audit_watch9_ack_replay(self):
        watch, plan, receipt = self.delivery_chain6()
        replay_receipt = self.execute10(
            plan, watch, lambda t, i, c: "ack-%d" % i,
            now=10001.0)
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            None, [receipt, replay_receipt], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn(
            "duplicate_ack_hash_set",
            out["current_audit"]["findings"])
        return out

    def plan10(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=160, now=10000.0)
        kwargs.update(overrides)
        return plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(watch, previous, **kwargs)

    def execute11(self, plan, watch, sender, kind="host",
                  now=10000.0, authorize=True):
        return execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain7(self, **plan_overrides):
        watch = self.audit_watch9_alert()
        plan = self.plan10(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute11(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt


    def audit_watch10_alert(self):
        watch, plan, _r = self.delivery_chain7()
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn(
            "require_no_unattempted_chunks_delivery",
            out["thresholds"])
        self.assertEqual(
            out["current_audit"][
                "unattempted_chunks_total"], 0)
        return out

    def audit_watch10_changed(self):
        watch, plan, receipt = self.delivery_chain7()
        prev = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([], plan, watch)
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch10_quiet(self):
        watch, plan, receipt = self.delivery_chain7()
        changed = self.audit_watch10_changed()
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def audit_watch10_ack_replay(self):
        watch, plan, receipt = self.delivery_chain7()
        replay_receipt = self.execute11(
            plan, watch, lambda t, i, c: "ack-%d" % i,
            now=10001.0)
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            None, [receipt, replay_receipt], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn(
            "duplicate_ack_hash_set",
            out["current_audit"]["findings"])
        return out

    def audit_watch10_unattempted(self):
        watch, plan, _r = self.delivery_chain7()
        def raiser(text, index, count):
            raise RuntimeError("boom-secret-marker")
        failed = self.execute11(plan, watch, raiser)
        self.assertEqual(failed["attempted_chunks"], 1)
        self.assertGreaterEqual(failed["chunk_count"], 2)
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(None, [failed], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertEqual(
            out["current_audit"]["unattempted_chunks_total"],
            failed["chunk_count"] - 1)
        self.assertIn("unattempted_chunks_present",
                      out["events"])
        self.assertIn(
            "require_no_unattempted_chunks_delivery",
            out["thresholds"])
        return out

    def plan11(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=192, now=10000.0)
        kwargs.update(overrides)
        return plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(watch, previous, **kwargs)

    def execute12(self, plan, watch, sender, kind="host",
                  now=10000.0, authorize=True):
        return execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)


    def delivery_chain8(self, **plan_overrides):
        watch = self.audit_watch10_alert()
        plan = self.plan11(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute12(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt

    def test_clean_audit_watch_quiet_not_fixed(self):
        watch, plan, receipt = self.delivery_chain8()
        audit = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([receipt], plan, watch)
        self.assertEqual(audit["status"], "clean", audit)
        self.assertTrue(audit["ok"])
        self.assertEqual(audit["findings"], [])
        self.assertEqual(audit["retry_attempts_total"], 0)
        self.assertEqual(audit["dead_letter_chunks_total"], 0)
        self.assertEqual(audit["nack_receipts_total"], 0)
        self.assertEqual(
            audit["partial_receipts_total"], 0)
        self.assertEqual(
            audit["retry_exhausted_receipts_total"], 0)
        self.assertEqual(
            audit["cooldown_violation_pairs_total"], 0)
        self.assertFalse(audit["ack_replay_present"])
        self.assertEqual(
            audit["ack_replay_receipts_total"], 0)
        self.assertEqual(
            audit["unattempted_chunks_total"], 0)
        self.assertNotIn("unattempted_chunks_present",
                         audit["findings"])
        self.assertFalse(
            audit["acknowledged_chunk_gap_present"])
        self.assertEqual(
            audit["acknowledged_chunk_gap_total"], 0)
        self.assertNotIn(
            "acknowledged_chunk_gap_present",
            audit["findings"])
        self.assertFalse(audit["fixed"])
        self.assertFalse(audit["external_send_performed"])
        self.assertNotIn("ops-secret", json.dumps(audit))
        self.assertNotIn("ack-0", json.dumps(audit))
        self.assertTrue(verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            audit, [receipt], plan, watch)["ok"])
        prev = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([], plan, watch)
        changed = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(prev, [receipt], plan, watch)
        self.assertEqual(changed["status"], "changed", changed)
        self.assertIn("host_acknowledged_gained",
                      changed["events"])
        self.assertTrue(verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed, prev, [receipt], plan, watch)["ok"])
        quiet = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(changed["current_audit"],
                          [receipt], plan, watch)
        self.assertEqual(quiet["status"], "quiet", quiet)
        self.assertFalse(quiet["fixed"])
        self.assertIn("require_no_retry_attempts",
                      quiet["thresholds"])

    def test_fixture_only_and_claimed_live_critical(self):
        watch = self.audit_watch10_alert()
        plan = self.plan11(watch)
        fixture = self.execute12(
            plan, watch, lambda t, i, c: "fixture-ack",
            kind="fixture")
        audit = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([fixture], plan, watch)
        self.assertEqual(audit["status"], "attention", audit)
        self.assertIn("only_fixture_delivery",
                      audit["findings"])
        self.assertIn("no_host_acknowledged_delivery",
                      audit["findings"])
        self.assertIn("fixture_delivery_present",
                      audit["findings"])
        _w2, _p2, host = self.delivery_chain8()
        fixture2 = self.execute12(
            _p2, _w2, lambda t, i, c: "fixture-ack",
            kind="fixture")
        mixed = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([host, fixture2], _p2, _w2)
        self.assertEqual(mixed["status"], "attention",
                         mixed)
        self.assertIn("fixture_delivery_present",
                      mixed["findings"])
        self.assertNotIn(
            "no_host_acknowledged_delivery",
            mixed["findings"])
        alert = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(None, [host, fixture2],
                          _p2, _w2)
        self.assertEqual(alert["status"], "alert", alert)
        self.assertIn("fixture_delivery_present",
                      alert["events"])
        relaxed = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            None, [host, fixture2], _p2, _w2,
            require_no_fixture_delivery=False)
        self.assertEqual(relaxed["status"], "changed",
                         relaxed)
        self.assertTrue(verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            relaxed, None, [host, fixture2],
            _p2, _w2)["ok"])
        self.assertEqual(watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            None, [host], _p2, _w2,
            require_no_fixture_delivery=1)["error_kind"],
            "require_no_fixture_delivery_must_be_bool")
        forged = dict(fixture,
                      proof_level="sender_acknowledged",
                      external_send_performed=True)
        audit = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([forged], plan, watch)
        self.assertIn("fixture_claimed_live",
                      audit["critical_findings"])
        self.assertIn("receipt_tampered", audit["findings"])
        _w, plan, receipt = self.delivery_chain8()
        claimed = dict(receipt, fixed=True)
        audit = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([claimed], plan, _w)
        self.assertIn("ack_claimed_fixed",
                      audit["critical_findings"])

    def test_tamper_secret_no_echo_and_caps(self):
        watch, plan, receipt = self.delivery_chain8()
        forged = dict(receipt, token="secret-marker-value")
        audit = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([forged], plan, watch)
        self.assertIn("receipt_tampered",
                      audit["critical_findings"])
        self.assertNotIn("secret-marker-value",
                         json.dumps(audit))
        clean = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([receipt], plan, watch)
        softened = dict(clean, status="attention",
                        findings=["dead_letter_present"],
                        token="secret-marker-value")
        checked = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(softened, [receipt], plan, watch)
        self.assertFalse(checked["ok"])
        self.assertNotIn("secret-marker-value",
                         json.dumps(checked))
        self.assertEqual(audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
            "nope", plan, watch)["error_kind"],
            "receipts_not_a_list")
        self.assertEqual(audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
            [receipt] * 65, plan, watch)["error_kind"],
            "receipt_count_cap_exceeded")
        bad_plan = dict(plan, fixed=True)
        self.assertEqual(audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
            [receipt], bad_plan, watch)["error_kind"],
            "plan_tampered")

    def test_dedupe_ack_replay_cooldown(self):
        watch, plan, receipt = self.delivery_chain8()
        second = self.execute12(
            plan, watch, lambda t, i, c: "ack2-%d" % i,
            now=20000.0)
        audit = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([receipt, second], plan, watch)
        self.assertIn(
            "duplicate_host_acknowledged_delivery",
            audit["critical_findings"])
        self.assertIn("multiple_host_attempts",
                      audit["findings"])
        replay = self.execute12(
            plan, watch, lambda t, i, c: "ack-%d" % i,
            now=20000.0)
        audit = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([receipt, replay], plan, watch)
        self.assertIn("duplicate_ack_hash_set",
                      audit["critical_findings"])
        soon = self.execute12(
            plan, watch, lambda t, i, c: "soon-%d" % i,
            now=10100.0)
        audit = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([receipt, soon], plan, watch)
        self.assertIn("cooldown_violation",
                      audit["critical_findings"])
        self.assertIn("cooldown_violation_present",
                      audit["findings"])
        self.assertEqual(
            audit["cooldown_violation_pairs_total"], 1)
        audit = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([receipt, receipt], plan, watch)
        self.assertIn("duplicate_receipt_id",
                      audit["findings"])
        replay_watch = self.audit_watch10_ack_replay()
        replay_plan = self.plan11(
            replay_watch,
            chunk_chars=256,
            require_no_ack_replay_delivery=False)
        self.assertEqual(replay_plan["status"], "planned",
                         replay_plan)
        self.assertTrue(replay_plan["ack_replay_present"])
        replay_receipt = self.execute12(
            replay_plan, replay_watch,
            lambda t, i, c: "fresh-%d" % i)
        audit = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
            [replay_receipt], replay_plan, replay_watch)
        self.assertTrue(audit["ack_replay_present"])
        self.assertEqual(
            audit["ack_replay_receipts_total"], 1)
        self.assertIn("ack_replay_present",
                      audit["findings"])
        alert = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            None, [replay_receipt], replay_plan,
            replay_watch)
        self.assertEqual(alert["status"], "alert", alert)
        self.assertIn("ack_replay_present",
                      alert["events"])
        self.assertIn("require_no_ack_replay_delivery",
                      alert["thresholds"])

    def test_partial_failed_dead_letter_completeness(self):
        watch = self.audit_watch10_alert()
        plan = self.plan11(watch, max_attempts=2)
        self.assertGreaterEqual(plan["chunk_count"], 2)

        def fail_second(text, index, count):
            if index == 0:
                return "ack-0"
            raise RuntimeError("boom-secret-marker")

        partial = self.execute12(plan, watch, fail_second)
        self.assertEqual(partial["status"], "partial", partial)
        audit = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([partial], plan, watch)
        for finding in ("partial_delivery_present",
                        "partial_present",
                        "retry_exhausted_present",
                        "nack_present",
                        "dead_letter_present",
                        "acknowledged_chunk_gap",
                        "no_host_acknowledged_delivery"):
            self.assertIn(finding, audit["findings"])
        self.assertEqual(audit["dead_letter_chunks_total"], 1)
        self.assertEqual(audit["nack_receipts_total"], 1)
        self.assertEqual(
            audit["partial_receipts_total"], 1)
        self.assertEqual(
            audit["retry_exhausted_receipts_total"], 1)
        self.assertNotIn("boom-secret-marker",
                         json.dumps(audit))
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(None, [partial], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("dead_letter_present", out["events"])
        self.assertIn("nack_present", out["events"])
        self.assertIn("partial_present", out["events"])
        self.assertIn("retry_exhausted_present",
                      out["events"])
        self.assertTrue(
            audit["acknowledged_chunk_gap_present"])
        self.assertGreaterEqual(
            audit["acknowledged_chunk_gap_total"], 1)
        self.assertIn(
            "acknowledged_chunk_gap_present",
            audit["findings"])
        self.assertIn("require_no_partial_delivery",
                      out["thresholds"])
        self.assertIn(
            "require_no_retry_exhausted_delivery",
            out["thresholds"])
        self.assertIn(
            "require_no_cooldown_violation_delivery",
            out["thresholds"])
        self.assertNotIn("cooldown_violation_present",
                         out["events"])
        self.assertIn("require_no_nack_delivery",
                      out["thresholds"])

        def always_fail(text, index, count):
            raise RuntimeError("boom-secret-marker")

        failed = self.execute12(plan, watch, always_fail)
        self.assertEqual(failed["status"], "failed", failed)
        audit = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([failed], plan, watch)
        self.assertIn("failed_delivery_present",
                      audit["findings"])
        self.assertIn("dead_letter_present", audit["findings"])
        self.assertIn("unattempted_chunks_present",
                      audit["findings"])
        self.assertEqual(
            audit["unattempted_chunks_total"],
            failed["chunk_count"] - failed["attempted_chunks"])
        self.assertGreaterEqual(
            audit["unattempted_chunks_total"], 1)
        self.assertNotIn("partial_present",
                         audit["findings"])
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(None, [failed], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("unattempted_chunks_present",
                      out["events"])
        self.assertIn(
            "require_no_unattempted_chunks_delivery",
            out["thresholds"])
        self.assertTrue(verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            out, None, [failed], plan, watch)["ok"])

    def test_retry_attempts_finding_and_sealed_threshold(self):
        watch = self.audit_watch10_alert()
        plan = self.plan11(watch, max_attempts=2)
        seen = {"n": 0}

        def flaky_once(text, index, count):
            if index == 0 and seen["n"] == 0:
                seen["n"] += 1
                raise RuntimeError("boom-secret-marker")
            return "ack-%d" % index

        receipt = self.execute12(plan, watch, flaky_once)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        audit = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([receipt], plan, watch)
        self.assertEqual(audit["status"], "attention", audit)
        self.assertIn("retry_attempts_present",
                      audit["findings"])
        self.assertNotIn("retry_attempts_present",
                         audit["critical_findings"])
        self.assertEqual(audit["retry_attempts_total"], 1)
        self.assertTrue(verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            audit, [receipt], plan, watch)["ok"])
        alert = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(None, [receipt], plan, watch)
        self.assertEqual(alert["status"], "alert", alert)
        self.assertIn("retry_attempts_present",
                      alert["events"])
        relaxed = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            None, [receipt], plan, watch,
            require_no_retry_attempts=False)
        self.assertEqual(relaxed["status"], "changed", relaxed)
        self.assertTrue(verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            relaxed, None, [receipt], plan, watch)["ok"])
        forged = copy.deepcopy(relaxed)
        forged["thresholds"][
            "require_no_retry_attempts"] = True
        self.assertFalse(verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            forged, None, [receipt], plan, watch)["ok"])
        self.assertEqual(watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            None, [receipt], plan, watch,
            require_no_retry_attempts=1)["error_kind"],
            "require_no_retry_attempts_must_be_bool")

    def test_watch_previous_and_threshold_caps(self):
        watch, plan, receipt = self.delivery_chain8()
        prev = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([], plan, watch)
        forged_prev = dict(prev, token="secret-marker-value")
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(forged_prev, [receipt], plan, watch)
        self.assertEqual(out["error_kind"],
                         "previous_audit_tampered")
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))
        other_watch = self.audit_watch10_changed()
        other_plan = self.plan11(other_watch)
        other_prev = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([], other_plan, other_watch)
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(other_prev, [receipt], plan, watch)
        self.assertEqual(out["error_kind"],
                         "previous_audit_plan_mismatch")
        for kwargs, kind in (
                (dict(max_tampered=True),
                 "max_tampered_not_int"),
                (dict(max_tampered=-1),
                 "max_tampered_negative"),
                (dict(max_tampered=65),
                 "max_tampered_cap_exceeded"),
                (dict(require_host_acknowledged=1),
                 "require_host_acknowledged_must_be_bool"),
                (dict(require_no_dead_letter=1),
                 "require_no_dead_letter_must_be_bool"),
                (dict(require_no_nack_delivery=1),
                 "require_no_nack_delivery_must_be_bool"),
                (dict(require_no_partial_delivery=1),
                 "require_no_partial_delivery_must_be_bool"),
                (dict(
                    require_no_retry_exhausted_delivery=1),
                 "require_no_retry_exhausted_delivery_must_be_bool"),
                (dict(
                    require_no_cooldown_violation_delivery=1),
                 "require_no_cooldown_violation_delivery_must_be_bool"),
                (dict(
                    require_no_ack_replay_delivery=1),
                 "require_no_ack_replay_delivery_must_be_bool"),
                (dict(
                    require_no_unattempted_chunks_delivery=1),
                 "require_no_unattempted_chunks_delivery_must_be_bool")):
            out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(None, [receipt], plan, watch,
                            **kwargs)
            self.assertEqual(out["error_kind"], kind, kwargs)
            self.assertFalse(out["external_send_performed"])

    def test_sealed_audit_spec_surfaces(self):
        spec = learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec()
        self.assertEqual(spec["status"], "sealed")
        self.assertEqual(spec["http_delivery"],
                         "sender_not_injected")
        self.assertEqual(spec["audit_surface"],
                         "GET pure read")
        self.assertEqual(spec["watch_surface"],
                         "GET pure read")
        self.assertEqual(spec["verify_surface"],
                         "GET pure read")
        self.assertEqual(spec["spec_surface"],
                         "GET pure read")
        self.assertEqual(spec["delivery_surface"],
                         "POST only")
        self.assertEqual(spec["delivery"],
                         "injected_sender_only")
        self.assertIn("retry_attempts_present",
                      spec["findings"])
        self.assertIn("retry_attempts_present",
                      spec["watch_events"])
        self.assertIn("dead_letter_present",
                      spec["findings"])
        self.assertIn("fixture_claimed_live",
                      spec["critical_findings"])
        self.assertIn("ack_claimed_fixed",
                      spec["critical_findings"])
        self.assertIn("require_no_retry_attempts",
                      spec["audit_watch_thresholds"])
        self.assertIn("fixture_delivery_present",
                      spec["findings"])
        self.assertIn("fixture_delivery_present",
                      spec["watch_events"])
        self.assertIn("require_no_fixture_delivery",
                      spec["audit_watch_thresholds"])
        self.assertIn(
            "acknowledged_chunk_gap_present",
            spec["findings"])
        self.assertIn(
            "acknowledged_chunk_gap_present",
            spec["watch_events"])
        self.assertIn(
            "require_no_acknowledged_chunk_gap_delivery",
            spec["audit_watch_thresholds"])
        self.assertIn("acknowledged_chunk_gap", spec)
        self.assertIn("nack_present", spec["findings"])
        self.assertIn("nack_present",
                      spec["watch_events"])
        self.assertIn("require_no_nack_delivery",
                      spec["audit_watch_thresholds"])
        self.assertIn("partial_present", spec["findings"])
        self.assertIn("partial_present",
                      spec["watch_events"])
        self.assertIn("require_no_partial_delivery",
                      spec["audit_watch_thresholds"])
        self.assertIn("retry_exhausted_present",
                      spec["findings"])
        self.assertIn("retry_exhausted_present",
                      spec["watch_events"])
        self.assertIn(
            "require_no_retry_exhausted_delivery",
            spec["audit_watch_thresholds"])
        self.assertIn("cooldown_violation_present",
                      spec["findings"])
        self.assertIn("cooldown_violation_present",
                      spec["watch_events"])
        self.assertIn(
            "require_no_cooldown_violation_delivery",
            spec["audit_watch_thresholds"])
        self.assertIn("ack_replay_present",
                      spec["findings"])
        self.assertIn("ack_replay_present",
                      spec["watch_events"])
        self.assertIn(
            "require_no_ack_replay_delivery",
            spec["audit_watch_thresholds"])
        self.assertIn("unattempted_chunks_present",
                      spec["findings"])
        self.assertIn("unattempted_chunks_present",
                      spec["watch_events"])
        self.assertIn(
            "require_no_unattempted_chunks_delivery",
            spec["audit_watch_thresholds"])
        self.assertFalse(spec["fixture_is_live"])
        self.assertFalse(spec["ack_is_fixed"])
        self.assertFalse(spec["watch_is_fixed"])
        self.assertFalse(spec["cleared_is_fixed"])
        self.assertFalse(spec["external_send_performed"])
        self.assertIn("consistency", spec["hash_meaning"])







if __name__ == "__main__":
    unittest.main()
