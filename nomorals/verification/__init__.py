"""Capability verification matrix organ — run as a verification
studio: Intake & Seeding specialists per domain, Records & Ledger,
Evidence QA (the quality bar), and Direction & Gaps, with the
pipeline inspectable in every summary.

Tracks verified vs unverified across LLM providers, voice/media
backends, bridges, and the tool-registry census — seeded only from
real repo sources, upgraded only by recorded checks with evidence.
See :mod:`nomorals.verification.matrix`.
"""

from .department import (
    SPECIALISTS,
    health,
    learning_stats,
    main,
    metrics,
    parallel_map,
    qa_self_check,
    record_outcome,
    resolve_workers,
    self_proof,
)
from .matrix import (
    DEPARTMENTS,
    DOMAINS,
    STATUSES,
    Row,
    build_matrix,
    clear_seed_cache,
    compact_ledger,
    department_report,
    diff_matrices,
    domain_risk,
    domain_weight,
    export_ledger,
    gaps,
    import_ledger,
    ledger_history,
    ledger_path,
    ledger_stats,
    load_ledger,
    org_chart,
    parse_date,
    query_rows,
    record_verification,
    register_domain,
    registered_domains,
    render_csv,
    render_gaps,
    render_human,
    render_markdown,
    repo_root,
    run_evidence_qa,
    seed_rows,
    stale_after_days,
    summarize,
    unregister_domain,
)

__all__ = [
    "DEPARTMENTS",
    "clear_seed_cache", "compact_ledger", "diff_matrices",
    "ledger_history", "ledger_stats", "query_rows",
    "register_domain", "registered_domains", "stale_after_days",
    "DOMAINS",
    "STATUSES",
    "Row",
    "build_matrix",
    "department_report", "gaps",
    "ledger_path",
    "load_ledger",
    "org_chart",
    "record_verification",
    "render_gaps",
    "render_human",
    "repo_root",
    "run_evidence_qa",
    "seed_rows",
    "summarize",
    # corporation surface (department organ)
    "SPECIALISTS", "health", "learning_stats", "main", "metrics",
    "parallel_map", "qa_self_check", "record_outcome",
    "resolve_workers", "self_proof",
    "domain_risk", "domain_weight", "export_ledger",
    "import_ledger", "parse_date", "render_csv",
    "render_markdown", "unregister_domain",
]
