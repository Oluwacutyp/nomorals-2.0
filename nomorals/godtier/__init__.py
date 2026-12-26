"""God-tier organ: the completeness scorecard studio.

A standalone audit corporation whose departments are real
submodules — direction/studio (parallel parsing lanes, incremental
cache), inventory, grading specialists, aggregation, QA, reporting,
records, plus the department-contract studio — composing into the
whole system via the tool registry, CLI ``main``, department
learning, and a versioned JSON work queue.  See
:mod:`nomorals.godtier.scorecard`.  Signals are proxies, not proof;
the scorecard advises and never gates the owner.
"""

from .query import (
    GODTIER_QUERY_ACTIONS,
    format_godtier_query,
    godtier_is_write,
    godtier_query,
)
from .departments import (
    CONTRACT,
    DEPARTMENTS_DISCLAIMER,
    DEPARTMENTS_SCHEMA,
    DepartmentGrade,
    DepartmentReport,
    build_departments,
    render_department,
    render_departments,
)
from .scorecard import (
    DISCLAIMER,
    SCHEMA,
    SPECIALISTS,
    AggregationDepartment,
    ClassInfo,
    InventoryDepartment,
    ModuleFacts,
    ModuleScore,
    PackageScore,
    QADepartment,
    ReportingDepartment,
    Scorecard,
    ScorecardStudio,
    SignalGrade,
    build_scorecard,
    cache_stats,
    clear_caches,
    default_root,
    grade_for,
    health,
    layer_for,
    learning_stats,
    main,
    metrics,
    render_module,
    render_package,
    render_summary,
    render_weakest,
    resolve_workers,
    self_proof,
)

__all__ = [
    "CONTRACT",
    "DEPARTMENTS_DISCLAIMER",
    "DEPARTMENTS_SCHEMA",
    "DISCLAIMER",
    "DepartmentGrade",
    "DepartmentReport",
    "build_departments",
    "render_department",
    "render_departments",
    "SCHEMA",
    "SPECIALISTS",
    "AggregationDepartment",
    "ClassInfo",
    "InventoryDepartment",
    "ModuleFacts",
    "ModuleScore",
    "PackageScore",
    "QADepartment",
    "ReportingDepartment",
    "Scorecard",
    "ScorecardStudio",
    "SignalGrade",
    "build_scorecard",
    "cache_stats",
    "clear_caches",
    "default_root",
    "grade_for",
    "health",
    "layer_for",
    "learning_stats",
    "main",
    "metrics",
    "render_module",
    "render_package",
    "render_summary",
    "render_weakest",
    "resolve_workers",
    "self_proof",
    # wave 270 parity query
    "GODTIER_QUERY_ACTIONS",
    "format_godtier_query",
    "godtier_is_write",
    "godtier_query",
]
