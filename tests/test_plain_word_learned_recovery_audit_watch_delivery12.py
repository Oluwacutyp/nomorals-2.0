"""Plain-word recovery audit-watch delivery tests.

Audit-watch delivery over the PR602 delivery
audit + audit-watch receipts: hash-verified prior/
watch, injected sender only, strict-bool authorize,
dedupe/cooldown, bounded retry/dead-letter, masked/
hashed targets, secret refusal no echo, closed
findings/events, hash receipt + verify re-derives,
receipt-only/no external send unless host sender
injected, library-only sealed spec, verify/spec GET
pure-read, delivery POST-only, HTTP/plain
sender_not_injected. Carries nack/partial/
retry_exhausted/cooldown_violation/ack_replay/
unattempted_chunks re-derived (ack_replay_present/
ack_replay_receipts_total and
unattempted_chunks_present/unattempted_chunks_total
sealed in plan+receipt core with strict-bool
require_no_ack_replay_delivery and
require_no_unattempted_chunks_delivery guards;
unknown totals refuse intact, never zero-filled),
fixture != live, ack/watch/cleared != fixed,
unkeyed sha256 = consistency not authenticity. Stacked PR602.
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
    learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec)
from tests.test_plain_word_learned_audit import entry

NOW = datetime.now(timezone.utc).replace(
    microsecond=0) + timedelta(hours=1)


class RecoveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryAuditWatchDeliveryTests(unittest.TestCase):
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

    def test_clean_host_delivery_verify_not_fixed(self):
        watch = self.audit_watch10_alert()
        plan = self.plan11(watch)
        self.assertEqual(plan["status"], "planned", plan)
        self.assertFalse(plan["ack_replay_present"])
        self.assertEqual(
            plan["ack_replay_receipts_total"], 0)
        self.assertTrue(
            plan["require_no_ack_replay_delivery"])
        self.assertFalse(
            plan["unattempted_chunks_present"])
        self.assertEqual(
            plan["unattempted_chunks_total"], 0)
        self.assertTrue(plan[
            "require_no_unattempted_chunks_delivery"])
        self.assertFalse(plan["external_send_performed"])
        self.assertNotIn("ops-secret", json.dumps(plan))
        self.assertTrue(verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)["ok"])
        receipt = self.execute12(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        self.assertFalse(receipt["ack_replay_present"])
        self.assertEqual(
            receipt["ack_replay_receipts_total"], 0)
        self.assertTrue(
            receipt["require_no_ack_replay_delivery"])
        self.assertFalse(
            receipt["unattempted_chunks_present"])
        self.assertEqual(
            receipt["unattempted_chunks_total"], 0)
        self.assertTrue(receipt[
            "require_no_unattempted_chunks_delivery"])
        self.assertTrue(receipt["external_send_performed"])
        self.assertFalse(receipt["fixed"])
        self.assertNotIn("ack-0", json.dumps(receipt))
        self.assertNotIn("ops-secret", json.dumps(receipt))
        self.assertTrue(verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(
            receipt, plan, watch)["ok"])
        spec = learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec()
        self.assertEqual(spec["status"], "sealed")
        self.assertEqual(spec["http_delivery"],
                         "sender_not_injected")
        self.assertEqual(spec["verify_surface"],
                         "GET pure read")
        self.assertEqual(spec["delivery_surface"],
                         "POST only")
        self.assertEqual(spec["delivery"],
                         "injected_sender_only")
        self.assertIn("require_no_dead_letter",
                      spec["audit_watch_thresholds"])
        self.assertIn("require_no_retry_attempts",
                      spec["audit_watch_thresholds"])
        self.assertIn("require_no_fixture_delivery",
                      spec["audit_watch_thresholds"])
        self.assertIn("require_no_nack_delivery",
                      spec["audit_watch_thresholds"])
        self.assertIn("nack_present",
                      spec["audit_findings"])
        self.assertIn("nack_present",
                      spec["audit_watch_events"])
        self.assertIn("require_no_partial_delivery",
                      spec["audit_watch_thresholds"])
        self.assertIn("partial_present",
                      spec["audit_findings"])
        self.assertIn("partial_present",
                      spec["audit_watch_events"])
        self.assertIn(
            "require_no_retry_exhausted_delivery",
            spec["audit_watch_thresholds"])
        self.assertIn("retry_exhausted_present",
                      spec["audit_findings"])
        self.assertIn("retry_exhausted_present",
                      spec["audit_watch_events"])
        self.assertIn(
            "require_no_cooldown_violation_delivery",
            spec["audit_watch_thresholds"])
        self.assertIn("cooldown_violation_present",
                      spec["audit_findings"])
        self.assertIn("cooldown_violation_present",
                      spec["audit_watch_events"])
        self.assertIn("require_no_ack_replay_delivery",
                      spec["delivery_guards"])
        self.assertIn(
            "require_no_unattempted_chunks_delivery",
            spec["delivery_guards"])
        self.assertIn("require_no_ack_replay_delivery",
                      spec["audit_watch_thresholds"])
        self.assertIn(
            "require_no_unattempted_chunks_delivery",
            spec["audit_watch_thresholds"])
        self.assertIn("ack_replay_present",
                      spec["audit_findings"])
        self.assertIn("ack_replay_present",
                      spec["audit_watch_events"])
        self.assertIn("ack_replay_present",
                      spec["ack_replay_findings"])
        self.assertIn("unattempted_chunks_present",
                      spec["audit_findings"])
        self.assertIn("unattempted_chunks_present",
                      spec["audit_watch_events"])
        self.assertIn("unattempted_chunks_present",
                      spec["unattempted_chunks_findings"])
        self.assertIn("duplicate_ack_hash_set",
                      spec["ack_replay_findings"])
        self.assertIn(
            "duplicate_host_acknowledged_delivery",
            spec["ack_replay_findings"])
        self.assertIn("fixture_delivery_present",
                      spec["audit_findings"])
        self.assertIn("fixture_delivery_present",
                      spec["audit_watch_events"])
        self.assertIn("retry_attempts_present",
                      spec["audit_findings"])
        self.assertIn("retry_attempts_present",
                      spec["audit_watch_events"])
        self.assertIn("dead_letter_present",
                      spec["audit_findings"])
        self.assertIn("dead_letter_present",
                      spec["audit_watch_events"])
        self.assertFalse(spec["fixture_is_live"])
        self.assertFalse(spec["ack_is_fixed"])
        self.assertFalse(spec["external_send_performed"])
        self.assertIn("consistency", spec["hash_meaning"])

    def test_fixture_delivery_never_live(self):
        watch = self.audit_watch10_alert()
        plan = self.plan11(watch)
        receipt = self.execute12(
            plan, watch, lambda t, i, c: "fixture-ack",
            kind="fixture")
        self.assertEqual(receipt["status"],
                         "fixture_delivered", receipt)
        self.assertEqual(receipt["proof_level"], "fixture")
        self.assertFalse(receipt["external_send_performed"])
        self.assertTrue(verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(
            receipt, plan, watch)["ok"])
        forged = dict(receipt, proof_level="sender_acknowledged",
                      external_send_performed=True)
        self.assertFalse(verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(
            forged, plan, watch)["ok"])

    def test_authorize_strict_bool_sender_seam(self):
        watch = self.audit_watch10_alert()
        calls = []

        def sender(t, i, c):
            calls.append(i)
            return "ack"

        self.assertEqual(self.plan11(
            watch, authorize=1)["error_kind"],
            "authorize_must_be_bool")
        self.assertEqual(self.plan11(
            watch,
            require_no_ack_replay_delivery=1)["error_kind"],
            "require_no_ack_replay_delivery_must_be_bool")
        self.assertEqual(self.plan11(
            watch,
            require_no_unattempted_chunks_delivery=1
            )["error_kind"],
            "require_no_unattempted_chunks_delivery_must_be_bool")
        self.assertEqual(self.plan11(
            watch, authorize=False)["error_kind"],
            "delivery_not_authorized")
        plan = self.plan11(watch)
        self.assertEqual(self.execute12(
            plan, watch, sender,
            authorize=1)["error_kind"],
            "authorize_must_be_bool")
        self.assertEqual(self.execute12(
            plan, watch, sender,
            authorize=False)["error_kind"],
            "delivery_not_authorized")
        self.assertEqual(self.execute12(
            plan, watch, None)["error_kind"],
            "sender_not_callable")
        self.assertEqual(self.execute12(
            plan, watch, sender,
            kind="http")["error_kind"],
            "unknown_sender_kind")
        self.assertEqual(calls, [])

    def test_dedupe_cooldown_previous_tampered(self):
        watch = self.audit_watch10_alert()
        plan = self.plan11(watch)
        receipt = self.execute12(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(self.plan11(
            watch, previous=receipt,
            now=20000.0)["error_kind"],
            "duplicate_delivery")
        other = self.audit_watch10_changed()
        self.assertEqual(self.plan11(
            other, previous=receipt,
            now=10100.0)["error_kind"],
            "delivery_cooldown_active")
        tampered = dict(receipt, token="secret-marker-value")
        out = self.plan11(other, previous=tampered,
                         now=20000.0)
        self.assertEqual(out["error_kind"],
                         "previous_receipt_tampered")
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))
        replay = self.audit_watch10_ack_replay()
        self.assertEqual(self.plan11(
            replay)["error_kind"],
            "ack_replay_delivery_refused")
        allowed = self.plan11(
            replay, chunk_chars=256,
            require_no_ack_replay_delivery=False)
        self.assertEqual(allowed["status"], "planned",
                         allowed)
        self.assertTrue(allowed["ack_replay_present"])
        self.assertFalse(
            allowed["require_no_ack_replay_delivery"])
        replay_receipt = self.execute12(
            allowed, replay, lambda t, i, c: "ack-%d" % i)
        self.assertTrue(
            replay_receipt["ack_replay_present"])
        forged = dict(allowed, ack_replay_present=False)
        self.assertFalse(verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(forged, replay)["ok"])
        self.assertEqual(
            allowed["ack_replay_receipts_total"],
            replay["current_audit"][
                "ack_replay_receipts_total"])
        unattempted = self.audit_watch10_unattempted()
        self.assertEqual(self.plan11(
            unattempted)["error_kind"],
            "unattempted_chunks_delivery_refused")
        allowed = self.plan11(
            unattempted, chunk_chars=256,
            require_no_unattempted_chunks_delivery=False)
        self.assertEqual(allowed["status"], "planned",
                         allowed)
        self.assertTrue(
            allowed["unattempted_chunks_present"])
        self.assertEqual(
            allowed["unattempted_chunks_total"],
            unattempted["current_audit"][
                "unattempted_chunks_total"])
        self.assertGreater(
            allowed["unattempted_chunks_total"], 0)
        self.assertFalse(allowed[
            "require_no_unattempted_chunks_delivery"])
        unattempted_receipt = self.execute12(
            allowed, unattempted,
            lambda t, i, c: "ack-%d" % i)
        self.assertTrue(unattempted_receipt[
            "unattempted_chunks_present"])
        self.assertEqual(
            unattempted_receipt[
                "unattempted_chunks_total"],
            allowed["unattempted_chunks_total"])
        forged = dict(
            allowed, unattempted_chunks_present=False,
            unattempted_chunks_total=0)
        self.assertFalse(
            verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(forged, unattempted)["ok"])

    def test_bounded_retry_and_dead_letter(self):
        watch = self.audit_watch10_alert()
        plan = self.plan11(watch, chunk_chars=192,
                          max_attempts=2)
        self.assertGreaterEqual(plan["chunk_count"], 2)
        seen = {"n": 0}

        def flaky_once(text, index, count):
            if index == 0 and seen["n"] == 0:
                seen["n"] += 1
                raise RuntimeError("boom-secret-marker")
            return "ack-%d" % index

        receipt = self.execute12(plan, watch, flaky_once)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        self.assertEqual(receipt["attempts_total"],
                         plan["chunk_count"] + 1)
        self.assertEqual(receipt["dead_letter_chunks"], [])
        self.assertNotIn("boom-secret-marker",
                         json.dumps(receipt))

        def always_fail_second(text, index, count):
            if index == 0:
                return "ack-0"
            raise RuntimeError("boom-secret-marker")

        partial = self.execute12(plan, watch,
                                always_fail_second)
        self.assertEqual(partial["status"], "partial", partial)
        self.assertEqual(partial["dead_letter_chunks"], [1])
        self.assertEqual(partial["error_kind"],
                         "sender_raised")
        self.assertTrue(verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(
            partial, plan, watch)["ok"])
        self.assertNotIn("boom-secret-marker",
                         json.dumps(partial))

    def test_caps_refuse_named_never_clamped(self):
        watch = self.audit_watch10_alert()
        cases = [
            (dict(channel="sms"), "unknown_channel"),
            (dict(recipient_ref=""), "recipient_ref_invalid"),
            (dict(chunk_chars=True), "chunk_chars_not_int"),
            (dict(chunk_chars=8), "chunk_cap_below_minimum"),
            (dict(chunk_chars=1001), "chunk_cap_exceeded"),
            (dict(cooldown_s=-1), "cooldown_negative"),
            (dict(cooldown_s=86401), "cooldown_cap_exceeded"),
            (dict(max_attempts=True), "max_attempts_not_int"),
            (dict(max_attempts=0),
             "max_attempts_below_minimum"),
            (dict(max_attempts=4), "max_attempts_cap_exceeded"),
            (dict(deliver_statuses=("bogus",)),
             "deliver_statuses_invalid"),
            (dict(deliver_statuses=("quiet",)),
             "audit_watch_status_not_deliverable"),
        ]
        for kwargs, kind in cases:
            out = self.plan11(watch, **kwargs)
            self.assertEqual(out["error_kind"], kind, kwargs)
            self.assertFalse(out["external_send_performed"])

    def test_tamper_matrix_secret_no_echo(self):
        watch = self.audit_watch10_alert()
        plan = self.plan11(watch)
        receipt = self.execute12(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        forged_watch = dict(watch, token="secret-marker-value")
        out = self.plan11(forged_watch)
        self.assertEqual(out["error_kind"],
                         "audit_watch_receipt_tampered")
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))
        self.assertEqual(render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(forged_watch), "")
        calls = []
        forged_plan = dict(plan, fixed=True,
                           token="secret-marker-value")
        self.assertFalse(verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
            forged_plan, watch)["ok"])
        refused = self.execute12(
            forged_plan, watch,
            lambda t, i, c: calls.append(i) or "ack")
        self.assertEqual(refused["error_kind"],
                         "plan_tampered")
        self.assertEqual(calls, [])
        self.assertNotIn("secret-marker-value",
                         json.dumps(refused))
        for mutate in (
                lambda r: r.update(status="partial"),
                lambda r: r.update(fixed=True),
                lambda r: r.update(
                    dead_letter_chunks=[0]),
                lambda r: r.update(
                    extra_key="secret-marker")):
            forged = copy.deepcopy(receipt)
            mutate(forged)
            checked = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(forged, plan, watch)
            self.assertFalse(checked["ok"], mutate)
            self.assertNotIn("secret-marker",
                             json.dumps(checked))

    def test_changed_quiet_and_render_digest(self):
        changed = self.audit_watch10_changed()
        plan = self.plan11(changed)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute12(
            plan, changed, lambda t, i, c: "ack")
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        quiet = self.audit_watch10_quiet()
        self.assertEqual(self.plan11(quiet)["error_kind"],
                         "audit_watch_status_not_deliverable")
        planned = self.plan11(
            quiet, deliver_statuses=("quiet",))
        self.assertEqual(planned["status"], "planned",
                         planned)
        digest = render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(changed)
        self.assertIn("dead_letter_chunks_total:", digest)
        self.assertIn("require_no_dead_letter:", digest)
        self.assertIn("require_no_retry_attempts:",
                      digest)
        self.assertIn("require_no_fixture_delivery:",
                      digest)
        self.assertIn("require_no_nack_delivery:",
                      digest)
        self.assertIn("nack_receipts_total:", digest)
        self.assertIn("require_no_partial_delivery:",
                      digest)
        self.assertIn("partial_receipts_total:", digest)
        self.assertIn(
            "require_no_retry_exhausted_delivery:",
            digest)
        self.assertIn(
            "retry_exhausted_receipts_total:", digest)
        self.assertIn(
            "require_no_cooldown_violation_delivery:",
            digest)
        self.assertIn(
            "cooldown_violation_pairs_total:", digest)
        self.assertIn("ack_replay_present:", digest)
        self.assertIn("ack_replay_receipts_total:", digest)
        self.assertIn(
            "require_no_ack_replay_delivery:", digest)
        self.assertIn(
            "unattempted_chunks_present:", digest)
        self.assertIn("unattempted_chunks_total:", digest)
        self.assertIn(
            "require_no_unattempted_chunks_delivery:",
            digest)
        self.assertIn("retry_attempts_total:", digest)
        self.assertNotIn("ops-secret", digest)



if __name__ == "__main__":
    unittest.main()
