"""Decision journal — calibrate the OWNER's life, not system routing.

See :mod:`nomorals.decisions.journal` for the design rules: honest
emptiness (no data → ``None``, never 0%), predictions recorded before
outcomes, append-only outcome history.
"""

from __future__ import annotations

from .journal import (
    CONFIDENCE_BUCKETS,
    Decision,
    DecisionJournal,
    OutcomeRevision,
)
from .service import (
    DECISION_VERBS,
    DecisionService,
    buttons_for_decisions,
    copyable,
    handle_decisions_command,
    render_frame,
)
from .query import (
    DECISIONS_QUERY_ACTIONS,
    decisions_is_write,
    decisions_query,
    format_decisions_query,
)
from .rfc import (
    KINDS,
    PERIOD_DAYS,
    STATUSES,
    Objection,
    Rfc,
    RfcComment,
    RfcError,
    RfcStore,
    RfcUsageError,
    handle_rfc,
    slugify,
)

__all__ = [
    "CONFIDENCE_BUCKETS",
    "Decision",
    "DecisionJournal",
    "DECISION_VERBS",
    "DECISIONS_QUERY_ACTIONS",
    "DecisionService",
    "KINDS",
    "Objection",
    "OutcomeRevision",
    "PERIOD_DAYS",
    "Rfc",
    "RfcComment",
    "RfcError",
    "RfcStore",
    "RfcUsageError",
    "STATUSES",
    "buttons_for_decisions",
    "copyable",
    "decisions_is_write",
    "decisions_query",
    "format_decisions_query",
    "handle_decisions_command",
    "handle_rfc",
    "render_frame",
    "slugify",
]
