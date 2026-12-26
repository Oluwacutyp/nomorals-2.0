"""Tier 0 promotion registry with rollback — a complete department.

Every Tier 0 promotion (a wiring change that promotes an existing
subsystem to a new canonical role) is recorded here with a rollback
function that restores the pre-promotion state. The department is
a corporation of specialist sub-departments, composed into one
system with one shared store:

- **state** — live registry store, audit history, action counters,
  true-label department learning (layer-0 leaf: stdlib only, the
  shared learning organ is used only when already loaded).
- **journal** — durable append-only event journal under
  ``$NM_HOME`` (schema-versioned, checksummed, compactable with
  backup), restart recovery and orphan detection.
- **registry** — promotions by generation, dependency declarations,
  verification, deep-copied public records.
- **engine** — exactly-once concurrent rollback, failed-state +
  retry, cascade that refuses to strand a failed dependent.
- **lanes** — dependency-wave parallel batch rollback, owner
  unlimited lane override, blocked-dependency verdicts.
- **planning** — dependency graph, dry-run rollback plan, audit.
- **supervision** — retry with backoff, stuck-rollback watchdog,
  registry prune/export, recovery supervision.
- **corporation** — metrics, health/status, QA gate, standalone
  proof, doctor CLI (``python -m nomorals.tier0_rollback``).
- **query** — validated paged parity composition for the
  endpoint/CLI/plain command (tenant+owner scoped, home-bound;
  record stays code-surface only, rollback fns are code).

Truly free: nothing here gates or moralises a promotion; the
journal, verification and dependency machinery are owner
sovereignty and reliability, and every limit is owner-overridable.
"""

from __future__ import annotations

from .corporation import (
    health,
    learning_stats,
    main,
    metrics,
    qa_self_check,
    self_proof,
)
from .engine import rollback
from .journal import (
    JOURNAL_SCHEMA,
    compact_journal,
    history,
    journal_stats,
    recover,
    verify_journal,
)
from .lanes import resolve_workers, rollback_all, rollback_many
from .planning import dependency_graph, promotion_audit, rollback_plan
from .query import (
    format_tier0_rollback_query,
    tier0_rollback_is_write,
    tier0_rollback_query,
)
from .registry import (
    _forget,
    clear_registry,
    forget_promotion,
    promotion_status,
    promotions,
    record_promotion,
)
from .state import DEPARTMENT, SPECIALISTS, record_outcome
from .supervision import (
    export_registry,
    prune_registry,
    rollback_with_retry,
    stuck_rollbacks,
)

__all__ = [
    "DEPARTMENT",
    "JOURNAL_SCHEMA",
    "SPECIALISTS",
    "clear_registry",
    "compact_journal",
    "dependency_graph",
    "export_registry",
    "forget_promotion",
    "format_tier0_rollback_query",
    "health",
    "history",
    "journal_stats",
    "learning_stats",
    "main",
    "metrics",
    "promotion_audit",
    "promotion_status",
    "promotions",
    "prune_registry",
    "qa_self_check",
    "record_outcome",
    "record_promotion",
    "recover",
    "resolve_workers",
    "rollback",
    "rollback_all",
    "rollback_many",
    "rollback_plan",
    "rollback_with_retry",
    "self_proof",
    "stuck_rollbacks",
    "tier0_rollback_is_write",
    "tier0_rollback_query",
    "verify_journal",
]
