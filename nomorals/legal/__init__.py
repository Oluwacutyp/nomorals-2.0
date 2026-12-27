"""Legal information surface — never legal advice.

The corporation around the specialists — lanes, batch pipelines,
parallel ticks, metrics, health, learning, QA, standalone proof —
lives in ``department.py``; ``python -m nomorals.legal`` proves it
alone. See README.md. Information, never advice; Devon is not a
lawyer — a truthful label, never a refusal.
"""

from .aid import (
    ANSWER_STYLES,
    LANGUAGE_NAMES,
    LANGUAGES,
    Answer,
    answer_legal_question,
    bill_answer,
    chunk_for_sms,
    control_legal,
    corpus_search,
    format_answer,
    format_answer_sms,
    letter_kinds,
    refer_lawyer,
    render_letter,
    triage,
)
from .contracts import (
    CLAUSE_CATEGORIES,
    CONTRACT_TYPES,
    DISCLAIMER,
    REVIEW_STYLES,
    ContractMeta,
    Finding,
    Review,
    ReviewDiff,
    categorize_clauses,
    compare_reviews,
    control_contract,
    detect_contract_type,
    extract_clauses,
    extract_metadata,
    extract_rights,
    format_diff,
    format_review,
    information_only_check,
    plain_english,
    review_contract,
)
from .department import (
    SPECIALISTS as LEGAL_SPECIALISTS,
)
from .department import (
    aid_batch,
    legal_health,
    research_batch,
    review_batch,
    run_ticks_parallel,
)
from .department import (
    department_action as legal_department_action,
)
from .department import (
    learning_stats as legal_learning_stats,
)
from .department import (
    metrics as legal_metrics,
)
from .department import (
    parallel_map as legal_parallel_map,
)
from .department import (
    qa_self_check as legal_qa_self_check,
)
from .department import (
    resolve_workers as legal_resolve_workers,
)
from .department import (
    self_proof as legal_self_proof,
)
from .jobs import ensure_legal_jobs
from .limits import caps as legal_caps
from .limits import format_caps
from .portfolio import (
    PORTFOLIO_CHECK_ACTION,
    PORTFOLIO_CRON,
    RENEWAL_BUCKETS,
    Contract,
    ContractPortfolio,
    Obligation,
    SLAStatus,
    TimelineEvent,
    control_contracts,
)
from .portfolio import (
    check_all as portfolio_check_all,
)
from .portfolio import (
    ensure_schedule as ensure_portfolio_schedule,
)
from .query import LEGAL_QUERY_ACTIONS, format_legal_query, legal_is_write, legal_query
from .regulatory import (
    ALERT_STYLES,
    OBLIGATION_CONTROLS,
    REGCHECK_ACTION,
    REGCHECK_CRON,
    REGULATORS,
    REGULATORY_CALENDAR,
    Control,
    RegulatoryItem,
    RegulatoryWatch,
    RegWatch,
    alert_text,
    control_regwatch,
    controls_for,
    impact_score,
    sync_calendar_to_portfolio,
    upcoming_deadlines,
)
from .regulatory import (
    check_all as regulatory_check_all,
)
from .regulatory import (
    ensure_schedule as ensure_regulatory_schedule,
)
from .research import (
    CONFIDENTIALITY,
    RESEARCH_STYLES,
    Citation,
    Evidence,
    LegalResearch,
    ResearchCitation,
    ResearchResult,
    control_research,
    expand_query,
    format_research,
    groundedness,
    research_citations,
    verify_citations,
)
from .status import format_status, legal_status

__all__ = [
    "LEGAL_QUERY_ACTIONS",
    "format_legal_query",
    "legal_is_write",
    "legal_query",
    "LEGAL_SPECIALISTS",
    "aid_batch",
    "legal_caps",
    "legal_department_action",
    "legal_health",
    "legal_learning_stats",
    "legal_metrics",
    "legal_parallel_map",
    "legal_qa_self_check",
    "legal_resolve_workers",
    "legal_self_proof",
    "research_batch",
    "review_batch",
    "run_ticks_parallel",
    "format_caps",
    "format_status",
    "legal_status",
    "ensure_legal_jobs",
    "DISCLAIMER",
    "CONTRACT_TYPES",
    "REVIEW_STYLES",
    "CLAUSE_CATEGORIES",
    "Finding",
    "Review",
    "ReviewDiff",
    "ContractMeta",
    "control_contract",
    "compare_reviews",
    "detect_contract_type",
    "extract_clauses",
    "extract_metadata",
    "extract_rights",
    "categorize_clauses",
    "format_diff",
    "format_review",
    "information_only_check",
    "plain_english",
    "review_contract",
    "LANGUAGES",
    "LANGUAGE_NAMES",
    "ANSWER_STYLES",
    "Answer",
    "answer_legal_question",
    "bill_answer",
    "chunk_for_sms",
    "control_legal",
    "corpus_search",
    "format_answer",
    "format_answer_sms",
    "letter_kinds",
    "refer_lawyer",
    "render_letter",
    "triage",
    "CONFIDENTIALITY",
    "RESEARCH_STYLES",
    "Citation",
    "ResearchCitation",
    "Evidence",
    "LegalResearch",
    "ResearchResult",
    "control_research",
    "expand_query",
    "format_research",
    "groundedness",
    "research_citations",
    "verify_citations",
    "PORTFOLIO_CHECK_ACTION",
    "PORTFOLIO_CRON",
    "RENEWAL_BUCKETS",
    "Contract",
    "Obligation",
    "SLAStatus",
    "TimelineEvent",
    "ContractPortfolio",
    "portfolio_check_all",
    "control_contracts",
    "ensure_portfolio_schedule",
    "REGCHECK_ACTION",
    "REGCHECK_CRON",
    "REGULATORS",
    "REGULATORY_CALENDAR",
    "ALERT_STYLES",
    "Control",
    "OBLIGATION_CONTROLS",
    "RegWatch",
    "RegulatoryItem",
    "RegulatoryWatch",
    "alert_text",
    "regulatory_check_all",
    "control_regwatch",
    "controls_for",
    "impact_score",
    "sync_calendar_to_portfolio",
    "upcoming_deadlines",
    "ensure_regulatory_schedule",
]
