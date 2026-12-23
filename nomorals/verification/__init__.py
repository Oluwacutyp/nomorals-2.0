"""Capability verification matrix organ — run as a verification
studio: Intake & Seeding specialists per domain, Records & Ledger,
Evidence QA (the quality bar), and Direction & Gaps, with the
pipeline inspectable in every summary.

Tracks verified vs unverified across LLM providers, voice/media
backends, bridges, and the tool-registry census — seeded only from
real repo sources, upgraded only by recorded checks with evidence.
See :mod:`nomorals.verification.matrix`.
"""

from .matrix import (
    DEPARTMENTS,
    DOMAINS,
    STATUSES,
    Row,
    build_matrix,
    department_report,
    gaps,
    ledger_path,
    load_ledger,
    org_chart,
    record_verification,
    render_gaps,
    render_human,
    repo_root,
    run_evidence_qa,
    seed_rows,
    summarize,
)

__all__ = [
    "DEPARTMENTS",
    "DOMAINS",
    "STATUSES",
    "Row",
    "build_matrix",
    "department_report",
    "gaps",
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
]
