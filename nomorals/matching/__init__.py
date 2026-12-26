"""Curated daily batches + mutual-preference matching (build-map #83).

Scarcity-as-ritual + two-sided matching, portable to every surface
that matches people or picks:

- #1 gig marketplace — daily gig picks, freelancer ↔ client matching
- #12 community — daily member highlights, member ↔ member matching
- #46 mentoring — daily learning picks, mentor ↔ mentee matching

Three small modules, one honest rule set:

1. **batches** — a small daily set of high-quality picks instead of
   infinite scroll. The day's batch is stable (same picks all day,
   new picks tomorrow). Scarcity creates ritual.
2. **stable** — Gale-Shapley two-sided stable matching. "One best
   pairing per day" beats infinite browsing for quality perception.
3. **questionnaire** — importance-weighted preference capture
   ("how important is remote work? 1–5") with an answer-more →
   better-results loop, plus front-loaded deal-breakers
   (budget, availability, intent) filtered BEFORE matching —
   the app absorbs the awkward conversation.

Everything is pure algorithms + SQLite storage, never raises, and
fully offline-testable.

``department`` is the corporation around the specialists:
specialists registry, parallel pipeline lanes (per-key ordering,
owner lane), the durable candidate index + run-ledger stores,
metrics/health, recovery, department learning/evolution, QA and
the standalone proof (``python -m nomorals.matching``).
"""

from __future__ import annotations

from .department import (
    MECHANISMS,
    SPECIALISTS,
    SURFACES,
    TOOL_SPEC,
    CandidateIndex,
    MatchRunLedger,
    add_candidates_many,
    curate_many,
    department_tool_spec,
    explain_many,
    feedback_many,
    keyed_parallel_map,
    learning_stats,
    match_many,
    matching_health,
    metrics,
    parallel_map,
    qa_self_check,
    record_outcome,
    resolve_workers,
    run_department_action,
    run_mechanism,
    score_many,
    self_proof,
    verify_many,
)
from .batches import (
    Candidate,
    DailyBatchStore,
    curate_daily,
    explain_pick,
    mmr_rerank,
)
from .questionnaire import (
    IMPORTANCE_WEIGHTS,
    SECTIONS,
    DealBreaker,
    Question,
    Questionnaire,
)
from .query import MATCHING_QUERY_ACTIONS, format_matching_query, matching_is_write, matching_query
from .stable import (
    CapacityMatchResult,
    MatchResult,
    RoommateResult,
    optimal_assignment,
    roommate_match,
    serial_dictatorship,
    stable_match,
    stable_match_capacities,
    top_trading_cycles,
    verify_roommate_stable,
    verify_stable,
)

__all__ = [
    "MECHANISMS",
    "SPECIALISTS",
    "SURFACES",
    "TOOL_SPEC",
    "CandidateIndex",
    "MatchRunLedger",
    "add_candidates_many",
    "curate_many",
    "department_tool_spec",
    "explain_many",
    "feedback_many",
    "keyed_parallel_map",
    "learning_stats",
    "match_many",
    "matching_health",
    "metrics",
    "parallel_map",
    "qa_self_check",
    "record_outcome",
    "resolve_workers",
    "run_department_action",
    "run_mechanism",
    "score_many",
    "self_proof",
    "verify_many",
    "Candidate",
    "DailyBatchStore",
    "curate_daily",
    "explain_pick",
    "mmr_rerank",
    "IMPORTANCE_WEIGHTS",
    "SECTIONS",
    "DealBreaker",
    "Question",
    "Questionnaire",
    "CapacityMatchResult",
    "MatchResult",
    "RoommateResult",
    "optimal_assignment",
    "roommate_match",
    "serial_dictatorship",
    "stable_match",
    "stable_match_capacities",
    "top_trading_cycles",
    "verify_roommate_stable",
    "verify_stable",
    "MATCHING_QUERY_ACTIONS", "matching_query", "matching_is_write", "format_matching_query",
]
