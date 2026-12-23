"""Token-budgeted context assembly for model calls.

The engine builds the canonical sections (system / mission / skills
(opt-in) / memory / artifacts / tools / goals / project / user profile /
history), compresses each to its :class:`ContextBudget` allocation with
explicit truncation markers, drops lowest-priority sections only if the
compressed total still exceeds the budget, and can snapshot/restore the
result or report reclaimable waste.

Assembly ordering modes (``ordering``): ``"priority"`` (canonical order),
``"cache"`` (stable prefix first, volatile tail last — keeps provider
prompt-caches hot), ``"rot"`` (load-bearing first with a key-fact echo at
the tail — fights lost-in-the-middle attention decay).

Layer L5: imports core (L1) only.  Everything else is duck-typed.
"""

from __future__ import annotations

from .budget import (
    BUDGET_PROFILES,
    DEFAULT_ALLOCATIONS,
    SECTION_NAMES,
    ContextBudget,
)
from .cache import (
    CachePlan,
    StabilityWarning,
    audit_prefix_stability,
    cache_plan,
    stable_fingerprint,
)
from .compress import (
    compress_section,
    extractive_summary,
    salient_extract,
    summarize_then_truncate,
)
from .engine import (
    DEFAULT_PREAMBLE,
    ORDERING_MODES,
    BuiltContext,
    ContextEngine,
)
from .scope import (
    ContextScope,
    context_scope,
    filter_sections,
    leakage_audit,
    record_visible,
    scoped_lines,
    scoped_records,
    section_visible,
    tag_record,
)
from .sections import (
    SECTION_PRIORITIES,
    Section,
    get_token_counter,
    priority_for,
    scoped_token_counter,
    set_token_counter,
    token_count,
    try_tiktoken_counter,
)
from .snapshots import (
    SnapshotStore,
    format_snapshot_diff,
    snapshot_diff,
    snapshot_from_dict,
    snapshot_to_dict,
)
from .waste import (
    WasteDetector,
    WasteFinding,
    WasteReport,
    classify_recoverability,
    simhash,
)

__all__ = [
    "BUDGET_PROFILES",
    "ORDERING_MODES",
    "CachePlan",
    "ContextBudget",
    "ContextScope",
    "DEFAULT_ALLOCATIONS",
    "DEFAULT_PREAMBLE",
    "BuiltContext",
    "ContextEngine",
    "SECTION_NAMES",
    "SECTION_PRIORITIES",
    "Section",
    "SnapshotStore",
    "StabilityWarning",
    "WasteDetector",
    "WasteFinding",
    "WasteReport",
    "audit_prefix_stability",
    "cache_plan",
    "classify_recoverability",
    "context_scope",
    "filter_sections",
    "leakage_audit",
    "record_visible",
    "scoped_lines",
    "scoped_records",
    "section_visible",
    "tag_record",
    "compress_section",
    "extractive_summary",
    "format_snapshot_diff",
    "get_token_counter",
    "priority_for",
    "salient_extract",
    "scoped_token_counter",
    "set_token_counter",
    "simhash",
    "snapshot_diff",
    "snapshot_from_dict",
    "snapshot_to_dict",
    "stable_fingerprint",
    "summarize_then_truncate",
    "token_count",
    "try_tiktoken_counter",
]
