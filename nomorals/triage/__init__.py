"""Issue triage department — the autocraft port (lane 83), raised
to a complete corporation.

Autocraft (storytold/autocraft, dual MIT/Apache-2.0) mirrors a
GitHub backlog into a local database and runs a model pipeline over
it. The portable core lives here: sync the mirror, find duplicate
groups, classify type + flags, assign P0–P4 priority, rank the work,
and ask the owner the scope questions. Review/Fix/Verify/Merge are
not ported — they need the Claude CLI + sandbox workers, and Devon
has her own code-fix machinery.

Submodules: ``store`` (durable mirror + decisions + write audit,
thread-safe, schema-versioned, corrupt-file recovery),
``similarity`` (duplicate candidates), ``classify`` (types, flags,
priority, work rank), ``engine`` (the pipeline), ``surface`` (chat
renders), ``github`` (vault-backed client), ``jobs`` (hourly tick),
``urgency`` (the repo-attention points table — the
craft-repo-status-app pattern: crash/data-loss words, labels,
triage levels, user reports, engagement, latest build, freshness),
``prassess`` (the PR landability truth table — the
craft-pr-review-tool pattern: nine first-match rows over draft /
problem / conflicted / inspected / running / CI / approved /
quality, with quality, ease and focus scores around it), and
``department`` (the corporation organ: specialist registry,
parallel priority lanes with per-repo FIFO + reserved owner lane,
learning/evolution with true labels, metrics/health/doctor, QA,
standalone proof).

Standalone: ``python -m nomorals.triage
doctor|capabilities|classify|batch|stats|self-test|demo|
speed-proof`` — synthetic issues, temp store, no network, no
credential, no model.

The public surface below is lazy (PEP 562): importing the package
stays cheap and never pulls the scheduler/GitHub seams; each name
loads its owning submodule on first use.
"""

from __future__ import annotations

from typing import Any

__all__ = [
    # department corporation
    "CAPABILITIES", "SPECIALISTS", "TOOL_SPEC", "TriagePipeline",
    "assess_issue", "audit_stale_decisions", "capability_matrix",
    "classify_many", "department_status", "doctor",
    "duplicates_many", "health", "learning_stats", "metrics",
    "pr_assess_many", "qa_self_check", "record_triage_outcome",
    "run_triage_department", "self_test", "specialist_registry",
    "speed_proof", "triage_repos", "triage_sizing", "urgency_rank",
    # engine + store
    "TriageEngine", "TriageStore", "triage_path",
    # classify / urgency / pr / similarity / surface
    "keyword_hint", "priority_for", "work_rank", "rank_issues",
    "score_issue", "assess_pr", "headline", "duplicate_candidates",
    "render_board", "render_queue", "render_decisions",
    "render_urgent", "render_pr_assessment",
    # seams + jobs
    "github_client", "github_not_connected_reason",
    "ensure_triage_job", "TRIAGE_JOB", "TRIAGE_SPEC",
    "TRIAGE_SYNC_TOOL",
]

_LAZY: dict[str, str] = {}
for _name in (
        "CAPABILITIES", "SPECIALISTS", "TOOL_SPEC", "TriagePipeline",
        "assess_issue", "audit_stale_decisions", "capability_matrix",
        "classify_many", "department_status", "doctor",
        "duplicates_many", "health", "learning_stats", "metrics",
        "pr_assess_many", "qa_self_check", "record_triage_outcome",
        "run_triage_department", "self_test", "specialist_registry",
        "speed_proof", "triage_repos", "triage_sizing",
        "urgency_rank"):
    _LAZY[_name] = "department"
_LAZY.update({
    "TriageEngine": "engine",
    "TriageStore": "store", "triage_path": "store",
    "keyword_hint": "classify", "priority_for": "classify",
    "work_rank": "classify",
    "rank_issues": "urgency", "score_issue": "urgency",
    "assess_pr": "prassess", "headline": "prassess",
    "duplicate_candidates": "similarity",
    "render_board": "surface", "render_queue": "surface",
    "render_decisions": "surface", "render_urgent": "surface",
    "render_pr_assessment": "surface",
    "github_client": "github",
    "github_not_connected_reason": "github",
    "ensure_triage_job": "jobs", "TRIAGE_JOB": "jobs",
    "TRIAGE_SPEC": "jobs", "TRIAGE_SYNC_TOOL": "jobs",
})
del _name


def __getattr__(name: str) -> Any:
    """Lazy public surface (PEP 562): load the owning submodule."""
    module_name = _LAZY.get(name)
    if module_name is None:
        raise AttributeError(
            f"module {__name__!r} has no attribute {name!r}")
    import importlib

    module = importlib.import_module(f".{module_name}", __package__)
    return getattr(module, name)


def __dir__() -> list[str]:
    """Declared surface for introspection/completion."""
    return sorted(__all__)
