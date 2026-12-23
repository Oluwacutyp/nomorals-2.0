"""Failure ledger for the Museum census — a complete department.

The Museum degrades instead of raising; this ledger is the other
half of that contract — every caught failure is recorded, grouped,
queryable, and readable back, run as a corporation of specialists:

- **model** — the Failure record and fingerprint.
- **state** — durable ring store, counters, acknowledgements,
  true-label department learning.
- **writer** — coalescing persistence lane with backoff; recording
  never waits on disk, ``flush()`` is the durability barrier.
- **ledger** — record/recent/query/groups/format/prune, never raises.
- **analytics** — trend buckets, alert thresholds, site and
  fingerprint reports, dry-run retention planning.
- **interchange** — export/import bundles with dedup, and the
  acknowledgement workflow (seen, never suppressed).
- **lanes** — parallel aggregation, owner-unlimited width.
- **corporation** — metrics, health, QA, standalone proof, CLI
  (``python -m nomorals.museum_failures``).

Truly free: the ledger records, it never gates, filters or
moralises; caps and retention are the owner's to set or lift.
"""

from __future__ import annotations

from .analytics import (
    alert_status,
    fingerprint_report,
    retention_plan,
    site_report,
    trend,
)
from .corporation import (
    health,
    learning_stats,
    main,
    metrics,
    qa_self_check,
    self_proof,
)
from .interchange import (
    acknowledge,
    acknowledged,
    export_bundle,
    import_failures,
    unacknowledge,
)
from .lanes import parallel_map, resolve_workers
from .ledger import (
    clear_failures,
    export_failures,
    failure_count,
    format_failures,
    groups,
    prune,
    query,
    recent_failures,
    record_failure,
)
from .model import FAILURE_SCHEMA, Failure
from .state import DEPARTMENT, SPECIALISTS, _store, record_outcome
from .writer import flush, restart_writer, writer_health

__all__ = [
    "DEPARTMENT",
    "FAILURE_SCHEMA",
    "SPECIALISTS",
    "Failure",
    "acknowledge",
    "acknowledged",
    "alert_status",
    "clear_failures",
    "export_bundle",
    "export_failures",
    "failure_count",
    "fingerprint_report",
    "flush",
    "format_failures",
    "groups",
    "health",
    "import_failures",
    "learning_stats",
    "main",
    "metrics",
    "parallel_map",
    "prune",
    "qa_self_check",
    "query",
    "recent_failures",
    "record_failure",
    "record_outcome",
    "resolve_workers",
    "restart_writer",
    "retention_plan",
    "self_proof",
    "site_report",
    "trend",
    "unacknowledge",
    "writer_health",
]
