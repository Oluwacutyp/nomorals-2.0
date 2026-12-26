"""Plain-word recovery delivery audit + audit-watch tests.

Audit-watch delivery over the PR641 delivery audit +
audit-watch receipts: hash-verified audit-watch
(intact recomputation, tamper/secret refusal no
echo), digest rendering, plan/execute/verify with
injected sender only, dedupe/cooldown, bounded
retry/dead-letter, ack_replay/unattempted guards
carried, plus acknowledged_chunk_gap_present/
acknowledged_chunk_gap_total sealed in plan+receipt
core re-derived from the verified current audit
with strict-bool
require_no_acknowledged_chunk_gap_delivery guard
(default true; unknown totals refuse intact, never
zero-filled as acknowledged; distinct from partial
receipts and unattempted chunks), caps refuse
named, sealed spec, library-only (HTTP/plain-words
sender_not_injected, not claimed wired), fixture
!= live, ack/watch != fixed. Stacked PR641.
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
    render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest,
    plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt,
    learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec,
)
from nomorals.tools.plain_word import (
    audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch,
    learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec)
from nomorals.tools.plain_word import (
    plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt,
    learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec,
    render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest)
from nomorals.tools.plain_word import (
    audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit,
    verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch,
    learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec)
from tests.test_plain_word_learned_audit import entry

NOW = datetime.now(timezone.utc).replace(
    microsecond=0) + timedelta(hours=1)


class RecoveryAuditWatchDelivery14AuditTests(unittest.TestCase):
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


    def audit_watch11_alert(self):
        watch, plan, _r = self.delivery_chain8()
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn(
            "require_no_acknowledged_chunk_gap_delivery",
            out["thresholds"])
        self.assertEqual(
            out["current_audit"][
                "acknowledged_chunk_gap_total"], 0)
        return out

    def audit_watch11_changed(self):
        watch, plan, receipt = self.delivery_chain8()
        prev = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([], plan, watch)
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch11_quiet(self):
        watch, plan, receipt = self.delivery_chain8()
        changed = self.audit_watch11_changed()
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def audit_watch11_gap(self):
        watch = self.audit_watch10_alert()
        plan = self.plan11(watch, max_attempts=2)
        def fail_second(text, index, count):
            if index == 0:
                return "ack-0"
            raise RuntimeError("boom-secret-marker")
        partial = self.execute12(plan, watch, fail_second)
        self.assertEqual(partial["status"], "partial",
                         partial)
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(None, [partial], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertTrue(
            out["current_audit"][
                "acknowledged_chunk_gap_present"])
        self.assertGreaterEqual(
            out["current_audit"][
                "acknowledged_chunk_gap_total"], 1)
        self.assertIn("acknowledged_chunk_gap_present",
                      out["events"])
        return out

    def plan12(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest",
                      recipient_ref="ops-secret-recipient",
                      chunk_chars=224, now=10000.0)
        kwargs.update(overrides)
        return plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(watch, previous, **kwargs)

    def execute13(self, plan, watch, sender, kind="host",
                  now=10000.0, authorize=True):
        return execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
            plan, watch, authorize=authorize,
            sender=sender, sender_kind=kind, now=now)

    def delivery_chain9(self, **plan_overrides):
        watch = self.audit_watch11_alert()
        plan = self.plan12(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute13(
            plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"],
                         "sender_acknowledged", receipt)
        return watch, plan, receipt

    def test_clean_delivery_not_fixed(self):
        watch, plan, receipt = self.delivery_chain9()
        self.assertFalse(plan["acknowledged_chunk_gap_present"])
        self.assertEqual(
            plan["acknowledged_chunk_gap_total"], 0)
        self.assertTrue(
            plan["require_no_acknowledged_chunk_gap_delivery"])
        self.assertFalse(
            receipt["acknowledged_chunk_gap_present"])
        self.assertFalse(receipt["fixed"])
        # Host-injected sender ack is the only send path;
        # ack is not recipient receipt and not fixed.
        self.assertTrue(receipt["external_send_performed"])
        self.assertNotIn("ops-secret", json.dumps(receipt))
        self.assertTrue(verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)["ok"])
        self.assertTrue(verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch)["ok"])
        digest = render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
        self.assertIn("acknowledged_chunk_gap_present: False",
                      digest)
        self.assertIn(
            "require_no_acknowledged_chunk_gap_delivery: True",
            digest)

    def test_gap_guard_refuses_and_relaxed_seals(self):
        watch = self.audit_watch11_gap()
        refused = self.plan12(watch)
        self.assertEqual(refused["status"], "refused",
                         refused)
        self.assertEqual(
            refused["error_kind"],
            "acknowledged_chunk_gap_delivery_refused")
        plan = self.plan12(
            watch,
            require_no_acknowledged_chunk_gap_delivery=False,
            require_no_unattempted_chunks_delivery=False,
            require_no_ack_replay_delivery=False,
            chunk_chars=384)
        self.assertEqual(plan["status"], "planned", plan)
        self.assertTrue(plan["acknowledged_chunk_gap_present"])
        self.assertGreaterEqual(
            plan["acknowledged_chunk_gap_total"], 1)
        receipt = self.execute13(
            plan, watch, lambda t, i, c: "fresh-%d" % i)
        self.assertTrue(
            receipt["acknowledged_chunk_gap_present"])
        self.assertTrue(verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)["ok"])
        self.assertTrue(verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch)["ok"])
        self.assertEqual(self.plan12(
            watch,
            require_no_acknowledged_chunk_gap_delivery=1
            )["error_kind"],
            "require_no_acknowledged_chunk_gap_delivery_must_be_bool")

    def test_tamper_secret_no_echo(self):
        watch, plan, receipt = self.delivery_chain9()
        forged = dict(watch, token="secret-marker-value")
        out = self.plan12(forged)
        self.assertEqual(out["status"], "refused", out)
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))
        softened = dict(plan,
                        acknowledged_chunk_gap_total=99)
        checked = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(softened, watch)
        self.assertFalse(checked["ok"])
        bad_receipt = dict(
            receipt, acknowledged_chunk_gap_present=True)
        self.assertFalse(
            verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(bad_receipt, plan, watch)["ok"])

    def test_dedupe_cooldown(self):
        watch, plan, receipt = self.delivery_chain9()
        dup = self.plan12(watch, previous=receipt,
                          now=20000.0)
        self.assertEqual(dup["error_kind"],
                         "duplicate_delivery")
        soon = self.plan12(
            watch, previous=dict(
                receipt, status="failed",
                sender_kind="host"),
            now=10100.0)
        # previous receipt hash no longer verifies after
        # status edit, so plan must refuse named, never
        # silently deliver inside cooldown.
        self.assertEqual(soon["status"], "refused", soon)

    def test_fixture_sender_not_live(self):
        watch = self.audit_watch11_alert()
        plan = self.plan12(watch)
        receipt = self.execute13(
            plan, watch, lambda t, i, c: "fixture-ack",
            kind="fixture")
        self.assertEqual(receipt["sender_kind"], "fixture")
        self.assertFalse(receipt["external_send_performed"])
        self.assertFalse(receipt["fixed"])
        self.assertTrue(verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch)["ok"])

    def test_partial_dead_letter(self):
        watch = self.audit_watch11_alert()
        plan = self.plan12(watch, max_attempts=2)
        self.assertGreaterEqual(plan["chunk_count"], 2)
        def fail_second(text, index, count):
            if index == 0:
                return "ack-0"
            raise RuntimeError("boom-secret-marker")
        partial = self.execute13(plan, watch, fail_second)
        self.assertEqual(partial["status"], "partial",
                         partial)
        self.assertNotIn("boom-secret-marker",
                         json.dumps(partial))
        self.assertTrue(verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(partial, plan, watch)["ok"])

    def test_caps_refuse_named(self):
        watch = self.audit_watch11_alert()
        self.assertEqual(
            self.plan12(watch, chunk_chars=15)["status"],
            "refused")
        self.assertEqual(
            self.plan12(watch, max_attempts=4)["status"],
            "refused")
        self.assertEqual(
            self.plan12(watch, authorize=False)["status"],
            "refused")
        quiet = self.audit_watch11_quiet()
        self.assertEqual(
            self.plan12(quiet)["error_kind"],
            "audit_watch_status_not_deliverable")

    def test_sealed_spec_surfaces(self):
        spec = learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec()
        self.assertEqual(spec["status"], "sealed")
        self.assertIn(
            "require_no_acknowledged_chunk_gap_delivery",
            spec["audit_watch_thresholds"])
        self.assertIn(
            "require_no_acknowledged_chunk_gap_delivery",
            spec["delivery_guards"])
        self.assertIn("acknowledged_chunk_gap_present",
                      spec["acknowledged_chunk_gap_findings"])
        self.assertEqual(spec["http_delivery"],
                         "sender_not_injected")
        self.assertEqual(spec["delivery_surface"],
                         "POST only")
        self.assertFalse(spec["fixture_is_live"])
        self.assertFalse(spec["ack_is_fixed"])
        self.assertFalse(spec["external_send_performed"])
        self.assertIn("consistency", spec["hash_meaning"])

    def delivery_chain_latest(self):
        watch, plan, receipt = self.delivery_chain9()
        return watch, plan, receipt

    def test_audit_watch_clean_present_false_not_fixed(self):
        watch, plan, receipt = self.delivery_chain9()
        audit = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([receipt], plan, watch)
        self.assertEqual(audit["status"], "clean", audit)
        self.assertIs(audit["unacknowledged_attempted_chunks_present"], False)
        self.assertEqual(audit["unacknowledged_attempted_chunks_total"], 0)
        self.assertFalse(audit["fixed"])
        self.assertFalse(audit["external_send_performed"])
        self.assertTrue(verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(audit, [receipt], plan, watch)["ok"])
        prev = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([], plan, watch)
        changed = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(prev, [receipt], plan, watch)
        self.assertEqual(changed["status"], "changed", changed)
        self.assertTrue(verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(changed, prev, [receipt], plan, watch)["ok"])
        quiet = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(quiet["status"], "quiet", quiet)
        self.assertFalse(quiet["fixed"])

    def test_audit_unacknowledged_attempted_present_or_null(self):
        watch, plan, receipt = self.delivery_chain9()
        forged = dict(receipt, token="secret-marker-value")
        audit = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([forged], plan, watch)
        self.assertIn("receipt_tampered", audit["critical_findings"])
        self.assertIsNone(audit["unacknowledged_attempted_chunks_present"])
        self.assertIsNone(audit["unacknowledged_attempted_chunks_total"])
        self.assertNotIn("secret-marker-value", json.dumps(audit))
        self.assertEqual(watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(None, [receipt], plan, watch, require_no_unacknowledged_attempted_chunks_delivery=1)["error_kind"], "require_no_unacknowledged_attempted_chunks_delivery_must_be_bool")
        self.assertEqual(audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([receipt] * 65, plan, watch)["error_kind"], "receipt_count_cap_exceeded")

    def test_audit_spec_surfaces(self):
        spec = learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec()
        self.assertEqual(spec["status"], "sealed")
        self.assertEqual(spec["http_delivery"], "sender_not_injected")
        self.assertEqual(spec["audit_surface"], "GET pure read")
        self.assertEqual(spec["watch_surface"], "GET pure read")
        self.assertEqual(spec["delivery_surface"], "POST only")
        self.assertIn("unacknowledged_attempted_chunks_present", spec["findings"])
        self.assertIn("unacknowledged_attempted_chunks_present", spec["watch_events"])
        self.assertIn("require_no_unacknowledged_attempted_chunks_delivery", spec["audit_watch_thresholds"])
        self.assertFalse(spec["fixture_is_live"])
        self.assertFalse(spec["ack_is_fixed"])
        self.assertFalse(spec["external_send_performed"])

    def audit_watch12_alert(self):
        watch, plan, _r = self.delivery_chain9()
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(None, [], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_unacknowledged_attempted_chunks_delivery", out["thresholds"])
        self.assertIs(out["current_audit"]["unacknowledged_attempted_chunks_present"], False)
        self.assertEqual(out["current_audit"]["unacknowledged_attempted_chunks_total"], 0)
        return out

    def audit_watch12_changed(self):
        watch, plan, receipt = self.delivery_chain9()
        prev = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([], plan, watch)
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(prev, [receipt], plan, watch)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch12_quiet(self):
        watch, plan, receipt = self.delivery_chain9()
        changed = self.audit_watch12_changed()
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(changed["current_audit"], [receipt], plan, watch)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def audit_watch12_unack(self):
        watch = self.audit_watch11_alert()
        plan = self.plan12(watch, max_attempts=2)
        def fail_second(text, index, count):
            if index == 0:
                return "ack-0"
            raise RuntimeError("boom-secret-marker")
        partial = self.execute13(plan, watch, fail_second)
        self.assertEqual(partial["status"], "partial", partial)
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(None, [partial], plan, watch)
        self.assertEqual(out["status"], "alert", out)
        self.assertIs(out["current_audit"]["unacknowledged_attempted_chunks_present"], True)
        self.assertGreaterEqual(out["current_audit"]["unacknowledged_attempted_chunks_total"], 1)
        return out

    def plan13(self, watch, previous=None, **overrides):
        kwargs = dict(authorize=True, channel="digest", recipient_ref="ops-secret-recipient", chunk_chars=224, now=10000.0)
        if previous is not None:
            kwargs["previous_receipt"] = previous
        kwargs.update(overrides)
        return plan_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(watch, **kwargs)

    def execute14(self, plan, watch, sender, kind="host", now=10000.0, authorize=True):
        return execute_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch, authorize=authorize, sender=sender, sender_kind=kind, now=now)

    def delivery_chain10(self, **plan_overrides):
        watch = self.audit_watch12_alert()
        plan = self.plan13(watch, **plan_overrides)
        self.assertEqual(plan["status"], "planned", plan)
        receipt = self.execute14(plan, watch, lambda t, i, c: "ack-%d" % i)
        self.assertEqual(receipt["status"], "sender_acknowledged", receipt)
        return watch, plan, receipt

    def test_next_clean_delivery_not_fixed(self):
        watch, plan, receipt = self.delivery_chain10()
        self.assertFalse(plan["acknowledged_chunk_gap_present"])
        self.assertIs(plan["unacknowledged_attempted_chunks_present"], False)
        self.assertEqual(plan["unacknowledged_attempted_chunks_total"], 0)
        self.assertEqual(
            plan["acknowledged_chunk_gap_total"], 0)
        self.assertTrue(
            plan["require_no_acknowledged_chunk_gap_delivery"])
        self.assertFalse(
            receipt["unacknowledged_attempted_chunks_present"] is True)
        self.assertFalse(receipt["fixed"])
        # Host-injected sender ack is the only send path;
        # ack is not recipient receipt and not fixed.
        self.assertTrue(receipt["external_send_performed"])
        self.assertNotIn("ops-secret", json.dumps(receipt))
        self.assertTrue(verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)["ok"])
        self.assertTrue(verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch)["ok"])
        digest = render_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_digest(watch)
        self.assertIn("acknowledged_chunk_gap_present: False",
                      digest)
        self.assertIn(
            "require_no_acknowledged_chunk_gap_delivery: True",
            digest)

    def test_next_gap_guard_refuses_and_relaxed_seals(self):
        watch = self.audit_watch12_unack()
        refused = self.plan13(watch, require_no_acknowledged_chunk_gap_delivery=False, require_no_unattempted_chunks_delivery=False, require_no_ack_replay_delivery=False)
        self.assertEqual(refused["status"], "refused",
                         refused)
        self.assertEqual(
            refused["error_kind"],
            "unacknowledged_attempted_chunks_delivery_refused")
        plan = self.plan13(
            watch,
            require_no_acknowledged_chunk_gap_delivery=False,
            require_no_unacknowledged_attempted_chunks_delivery=False,
            require_no_unattempted_chunks_delivery=False,
            require_no_ack_replay_delivery=False,
            chunk_chars=384)
        self.assertEqual(plan["status"], "planned", plan)
        self.assertIs(plan["unacknowledged_attempted_chunks_present"], True)
        self.assertGreaterEqual(
            plan["unacknowledged_attempted_chunks_total"], 1)
        receipt = self.execute14(
            plan, watch, lambda t, i, c: "fresh-%d" % i)
        self.assertTrue(
            receipt["unacknowledged_attempted_chunks_present"] is True)
        self.assertTrue(verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(plan, watch)["ok"])
        self.assertTrue(verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch)["ok"])
        self.assertEqual(self.plan13(
            watch,
            require_no_acknowledged_chunk_gap_delivery=1
            )["error_kind"],
            "require_no_acknowledged_chunk_gap_delivery_must_be_bool")

    def test_next_tamper_secret_no_echo(self):
        watch, plan, receipt = self.delivery_chain10()
        forged = dict(watch, token="secret-marker-value")
        out = self.plan13(forged)
        self.assertEqual(out["status"], "refused", out)
        self.assertNotIn("secret-marker-value",
                         json.dumps(out))
        softened = dict(plan,
                        unacknowledged_attempted_chunks_total=99)
        checked = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(softened, watch)
        self.assertFalse(checked["ok"])
        bad_receipt = dict(
            receipt, unacknowledged_attempted_chunks_present=True)
        self.assertFalse(
            verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(bad_receipt, plan, watch)["ok"])

    def test_next_dedupe_cooldown(self):
        watch, plan, receipt = self.delivery_chain10()
        dup = self.plan13(watch, previous=receipt,
                          now=20000.0)
        self.assertEqual(dup["error_kind"],
                         "duplicate_delivery")
        soon = self.plan13(
            watch, previous=dict(
                receipt, status="failed",
                sender_kind="host"),
            now=10100.0)
        # previous receipt hash no longer verifies after
        # status edit, so plan must refuse named, never
        # silently deliver inside cooldown.
        self.assertEqual(soon["status"], "refused", soon)

    def test_next_fixture_sender_not_live(self):
        watch = self.audit_watch12_alert()
        plan = self.plan13(watch)
        receipt = self.execute14(
            plan, watch, lambda t, i, c: "fixture-ack",
            kind="fixture")
        self.assertEqual(receipt["sender_kind"], "fixture")
        self.assertFalse(receipt["external_send_performed"])
        self.assertFalse(receipt["fixed"])
        self.assertTrue(verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch)["ok"])

    def test_next_partial_dead_letter(self):
        watch = self.audit_watch12_alert()
        plan = self.plan13(watch, max_attempts=2)
        self.assertGreaterEqual(plan["chunk_count"], 2)
        def fail_second(text, index, count):
            if index == 0:
                return "ack-0"
            raise RuntimeError("boom-secret-marker")
        partial = self.execute14(plan, watch, fail_second)
        self.assertEqual(partial["status"], "partial",
                         partial)
        self.assertNotIn("boom-secret-marker",
                         json.dumps(partial))
        self.assertTrue(verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(partial, plan, watch)["ok"])

    def test_next_caps_refuse_named(self):
        watch = self.audit_watch12_alert()
        self.assertEqual(
            self.plan13(watch, chunk_chars=15)["status"],
            "refused")
        self.assertEqual(
            self.plan13(watch, max_attempts=4)["status"],
            "refused")
        self.assertEqual(
            self.plan13(watch, authorize=False)["status"],
            "refused")
        quiet = self.audit_watch12_quiet()
        self.assertEqual(
            self.plan13(quiet)["error_kind"],
            "audit_watch_status_not_deliverable")

    def test_next_sealed_spec_surfaces(self):
        spec = learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_spec()
        self.assertEqual(spec["status"], "sealed")
        self.assertIn(
            "require_no_acknowledged_chunk_gap_delivery",
            spec["audit_watch_thresholds"])
        self.assertIn(
            "require_no_acknowledged_chunk_gap_delivery",
            spec["delivery_guards"])
        self.assertIn("acknowledged_chunk_gap_present",
                      spec["acknowledged_chunk_gap_findings"])
        self.assertIn("require_no_unacknowledged_attempted_chunks_delivery", spec["delivery_guards"])
        self.assertIn("unacknowledged_attempted_chunks_present", spec["unacknowledged_attempted_chunks_findings"])
        self.assertEqual(spec["http_delivery"],
                         "sender_not_injected")
        self.assertEqual(spec["delivery_surface"],
                         "POST only")
        self.assertFalse(spec["fixture_is_live"])
        self.assertFalse(spec["ack_is_fixed"])
        self.assertFalse(spec["external_send_performed"])
        self.assertIn("consistency", spec["hash_meaning"])

    def test_unacknowledged_attempted_present_or_null_sealed(self):
        watch, plan, receipt = self.delivery_chain10()
        self.assertIs(receipt["unacknowledged_attempted_chunks_present"], False)
        self.assertEqual(receipt["unacknowledged_attempted_chunks_total"], 0)
        self.assertTrue(verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_receipt(receipt, plan, watch)["ok"])
        self.assertEqual(self.plan13(watch, require_no_unacknowledged_attempted_chunks_delivery=1)["error_kind"], "require_no_unacknowledged_attempted_chunks_delivery_must_be_bool")
        forged = dict(watch, token="secret-marker-value")
        out = self.plan13(forged)
        self.assertEqual(out["status"], "refused", out)
        self.assertNotIn("secret-marker-value", json.dumps(out))

    def audit_watch13_alert(self):
        watch_, plan, _r = self.delivery_chain10()
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(None, [], plan, watch_)
        self.assertEqual(out["status"], "alert", out)
        self.assertIn("require_no_plan_only_delivery",
                      out["thresholds"])
        self.assertIs(out["current_audit"]["plan_only_present"], True)
        self.assertEqual(out["current_audit"]["plan_only_total"], 1)
        return out

    def audit_watch13_changed(self):
        watch_, plan, receipt = self.delivery_chain10()
        prev = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([], plan, watch_)
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(prev, [receipt], plan, watch_)
        self.assertEqual(out["status"], "changed", out)
        return out

    def audit_watch13_quiet(self):
        watch_, plan, receipt = self.delivery_chain10()
        changed = self.audit_watch13_changed()
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            changed["current_audit"], [receipt], plan, watch_)
        self.assertEqual(out["status"], "quiet", out)
        return out

    def test_delivery_audit_clean_sent_not_plan_only(self):
        watch_, plan, receipt = self.delivery_chain10()
        out = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([receipt], plan, watch_)
        self.assertEqual(out["status"], "clean", out)
        self.assertEqual(out["sent_receipts_total"], 1)
        self.assertIs(out["plan_only_present"], False)
        self.assertEqual(out["plan_only_total"], 0)
        self.assertIs(out["fixed_claimed"], False)
        self.assertIs(out["ack_is_fixed"], False)
        self.assertIs(out["fixture_is_live"], False)
        self.assertEqual(out["learned_lifecycle"], "proposal_only")
        self.assertEqual(out["quarantine_policy"],
                         "never_overwrite_never_delete")
        self.assertFalse(out["fixed"])
        self.assertFalse(out["external_send_performed"])
        self.assertTrue(verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(out, [receipt], plan, watch_)["ok"])

    def test_delivery_audit_plan_only_present_or_null(self):
        watch_, plan, receipt = self.delivery_chain10()
        empty = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([], plan, watch_)
        self.assertIs(empty["plan_only_present"], True)
        self.assertEqual(empty["plan_only_total"], 1)
        self.assertEqual(empty["sent_receipts_total"], 0)
        self.assertIn("plan_only_delivery_present", empty["findings"])
        forged = dict(receipt, token="secret-marker-value")
        bad = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([forged], plan, watch_)
        self.assertIsNone(bad["plan_only_present"])
        self.assertIsNone(bad["plan_only_total"])
        self.assertNotIn("secret-marker-value", json.dumps(bad))

    def test_delivery_audit_forged_claims_critical(self):
        watch_, plan, receipt = self.delivery_chain10()
        forged = dict(receipt, fixed=True)
        out = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([forged], plan, watch_)
        self.assertIn("forged_claims_present",
                      out["critical_findings"])
        self.assertIn("ack_claimed_fixed", out["critical_findings"])
        self.assertGreaterEqual(out["forged_claims_total"], 1)
        self.assertIs(out["fixed_claimed"], False)
        sent_forged = dict(receipt, acknowledged_chunks=0)
        out2 = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([sent_forged], plan, watch_)
        self.assertIn("forged_claims_present",
                      out2["critical_findings"])

    def test_delivery_audit_envelope_keys_rederived(self):
        watch_, plan, receipt = self.delivery_chain10()
        extra = dict(receipt, token="secret-marker-value")
        out = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([extra], plan, watch_)
        self.assertIn("envelope_keys_mismatch",
                      out["critical_findings"])
        self.assertEqual(out["envelope_keys_mismatch_total"], 1)
        self.assertNotIn("secret-marker-value", json.dumps(out))
        missing = dict(receipt)
        missing.pop("ack_hashes")
        out2 = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([missing], plan, watch_)
        self.assertEqual(out2["envelope_keys_mismatch_total"], 1)
        clean = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([receipt], plan, watch_)
        self.assertEqual(clean["envelope_keys_mismatch_total"], 0)
        self.assertIs(clean["envelope_keys_mismatch_present"], False)

    def test_delivery_audit_duplicates_counted(self):
        watch_, plan, receipt = self.delivery_chain10()
        out = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([receipt, receipt, receipt], plan, watch_)
        self.assertEqual(out["duplicate_receipt_ids_total"], 2)
        self.assertEqual(out["duplicate_ack_hash_sets_total"], 2)
        self.assertIn("duplicate_receipts_present", out["findings"])
        self.assertIn("duplicate_receipt_id", out["findings"])
        watched = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(None, [receipt, receipt], plan, watch_)
        self.assertEqual(watched["status"], "alert", watched)
        self.assertIn("duplicate_receipts_present",
                      watched["events"])

    def test_delivery_audit_fixture_not_sent_not_live(self):
        watch_ = self.audit_watch12_alert()
        plan = self.plan13(watch_)
        receipt = self.execute14(
            plan, watch_, lambda t, i, c: "fixture-ack",
            kind="fixture")
        out = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([receipt], plan, watch_)
        self.assertEqual(out["sent_receipts_total"], 0)
        self.assertIs(out["plan_only_present"], True)
        self.assertIs(out["fixture_is_live"], False)
        self.assertIn("fixture_delivery_present", out["findings"])

    def test_audit_watch13_recount_changed_quiet(self):
        alert = self.audit_watch13_alert()
        self.assertIn("plan_only_present", alert["events"])
        changed = self.audit_watch13_changed()
        self.assertIs(
            changed["current_audit"]["plan_only_present"], False)
        quiet = self.audit_watch13_quiet()
        self.assertFalse(quiet["fixed"])
        watch_, plan, receipt = self.delivery_chain10()
        prev = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([], plan, watch_)
        self.assertTrue(verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            changed, prev, [receipt], plan, watch_)["ok"])

    def test_audit_watch13_sealed_zero_thresholds(self):
        watch_, plan, receipt = self.delivery_chain10()
        for name in ("require_no_plan_only_delivery",
                     "require_no_forged_claims_delivery",
                     "require_no_duplicate_receipts_delivery",
                     "require_no_envelope_keys_mismatch_delivery"):
            out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(None, [receipt], plan, watch_,
                          **{name: 1})
            self.assertEqual(out["status"], "refused", out)
            self.assertEqual(out["error_kind"],
                             name + "_must_be_bool")
        relaxed = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            None, [], plan, watch_,
            require_host_acknowledged=False,
            require_no_plan_only_delivery=False)
        self.assertNotEqual(relaxed["status"], "alert", relaxed)
        self.assertFalse(
            relaxed["thresholds"]["require_no_plan_only_delivery"])

    def test_delivery_audit_verify_softened_refused(self):
        watch_, plan, receipt = self.delivery_chain10()
        out = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([receipt, receipt], plan, watch_)
        softened = dict(out, duplicate_receipt_ids_total=0,
                        findings=[], critical_findings=[],
                        status="clean", ok=True)
        checked = verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(
            softened, [receipt, receipt], plan, watch_)
        self.assertFalse(checked["ok"])
        watched = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(None, [receipt, receipt], plan, watch_)
        forged_quiet = dict(watched, status="quiet", ok=True,
                            events=["baseline"])
        self.assertFalse(verify_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch(
            forged_quiet, None, [receipt, receipt],
            plan, watch_)["ok"])

    def test_delivery_audit_spec_surfaces(self):
        out = learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_spec()
        self.assertEqual(out["status"], "sealed")
        for name in ("require_no_plan_only_delivery",
                     "require_no_forged_claims_delivery",
                     "require_no_duplicate_receipts_delivery",
                     "require_no_envelope_keys_mismatch_delivery"):
            self.assertIn(name, out["audit_watch_thresholds"])
        for finding in ("plan_only_delivery_present",
                        "forged_claims_present",
                        "envelope_keys_mismatch",
                        "duplicate_receipts_present"):
            self.assertIn(finding, out["findings"])
        self.assertIn("forged_claims_present",
                      out["critical_findings"])
        self.assertIn("plan_only_present", out["watch_events"])
        self.assertEqual(out["learned_lifecycle"], "proposal_only")
        self.assertEqual(out["quarantine_policy"],
                         "never_overwrite_never_delete")
        self.assertIs(out["fixed_claimed"], False)
        self.assertEqual(out["http_delivery"], "sender_not_injected")
        self.assertEqual(out["audit_surface"], "GET pure read")
        self.assertEqual(out["watch_surface"], "GET pure read")
        self.assertEqual(out["delivery_surface"], "POST only")
        self.assertFalse(out["fixture_is_live"])
        self.assertFalse(out["ack_is_fixed"])

    def test_delivery_audit_refusals_named(self):
        watch_, plan, receipt = self.delivery_chain10()
        self.assertEqual(audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
            "nope", plan, watch_)["error_kind"],
            "receipts_not_a_list")
        bad_plan = dict(plan, chunk_count=99)
        self.assertEqual(audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery(
            [receipt], bad_plan, watch_)["error_kind"],
            "plan_tampered")
        prev = audit_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery([], plan, watch_)
        tampered_prev = dict(prev, token="secret-marker-value")
        out = watch_learned_recovery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit_watch_delivery_audit(tampered_prev, [receipt], plan, watch_)
        self.assertEqual(out["error_kind"],
                         "previous_audit_tampered")
        self.assertNotIn("secret-marker-value", json.dumps(out))


if __name__ == "__main__":
    unittest.main()
