"""God-tier organ: the completeness scorecard studio.

A standalone audit corporation (direction, inventory, grading
specialists, aggregation, QA, reporting) that also composes into the
whole system via the tool registry, CLI ``main``, and a versioned
JSON work queue. See :mod:`nomorals.godtier.scorecard`. Signals are
proxies, not proof; the scorecard advises and never gates the owner.
"""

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
    default_root,
    grade_for,
    layer_for,
    main,
    render_module,
    render_package,
    render_summary,
    render_weakest,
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
    "default_root",
    "grade_for",
    "layer_for",
    "main",
    "render_module",
    "render_package",
    "render_summary",
    "render_weakest",
]
