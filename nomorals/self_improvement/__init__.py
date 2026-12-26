"""Self-improvement department: autonomous training corporation.

Public surface (stable): ``SelfImprovementJob`` /
``AutomaticTrainingJob`` (crash-resumable collect→curate→train→
evaluate→promote), ``TrainingJobResult``, ``PIPELINE_STEPS``, plus
the department corporation (specialists, evolution-brief
consumption of failure digest + department learning + deep-eval,
honest verified/unverified evidence, metrics, health, QA,
standalone proof) from ``department.py``.  Run standalone:
``python -m nomorals.self_improvement [demo|doctor|health|json]``.
"""

from .department import (
    DEPARTMENT,
    PIPELINE,
    SPECIALISTS,
    TOOL_SPEC,
    deep_eval_evidence,
    evolution_brief,
    evolution_targets,
    health,
    learning_stats,
    main,
    metrics,
    qa_self_check,
    record_outcome,
    register_tool,
    resolve_workers,
    self_improvement_health,
    self_proof,
    verification_summary,
)
from .query import (
    format_self_improvement_query,
    self_improvement_is_write,
    self_improvement_query,
)
from .pipeline import (
    PIPELINE_STEPS,
    AutomaticTrainingJob,
    SelfImprovementJob,
    TrainingJobResult,
)

__all__ = [
    "DEPARTMENT",
    "PIPELINE",
    "PIPELINE_STEPS",
    "SPECIALISTS",
    "TOOL_SPEC",
    "AutomaticTrainingJob",
    "SelfImprovementJob",
    "TrainingJobResult",
    "deep_eval_evidence",
    "evolution_brief",
    "evolution_targets",
    "health",
    "learning_stats",
    "main",
    "metrics",
    "qa_self_check",
    "record_outcome",
    "register_tool",
    "resolve_workers",
    "self_improvement_health",
    "self_proof",
    "verification_summary",
    "format_self_improvement_query",
    "self_improvement_is_write",
    "self_improvement_query",
]
