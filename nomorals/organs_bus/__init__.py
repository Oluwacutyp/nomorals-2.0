"""Organs bus department: durable organ event bus corporation.

Public surface (stable): ``PersistedBus`` (durable JSONL store,
exactly-once drain, parallel per-topic dispatch lanes, dead
letters + replay), ``BusFull`` backpressure, promotion registry,
plus the department corporation (specialists, metrics, health,
learning/evolution, QA, standalone proof) from ``department.py``
and the lane specialist from ``lanes.py``.  Run standalone:
``python -m nomorals.organs_bus [demo|doctor|health|json]``.
Wave 250 adds the parity query (``query.py``): one validated
composition for CLI, brain tool and ``GET/POST
/v1/devon/organs_bus``.
"""

from .bus import BusFull, PersistedBus, promotion_active, register_promotion
from .department import (
    DEPARTMENT,
    PIPELINE,
    SPECIALISTS,
    TOOL_SPEC,
    capability_matrix,
    department_status,
    doctor,
    evolution_targets,
    health,
    learning_stats,
    main,
    metrics,
    organs_bus_health,
    qa_self_check,
    record_outcome,
    register_learning_hooks,
    register_sizing_hook,
    register_tool,
    resolve_workers,
    run_organs_bus_department,
    self_proof,
    specialist_registry,
    speed_proof,
)
from .lanes import LaneFull, TopicLaneExecutor
from .query import (
    ORGANS_BUS_QUERY_ACTIONS,
    format_organs_bus_query,
    organs_bus_is_write,
    organs_bus_query,
)

__all__ = [
    "DEPARTMENT",
    "PIPELINE",
    "SPECIALISTS",
    "TOOL_SPEC",
    "BusFull",
    "LaneFull",
    "PersistedBus",
    "TopicLaneExecutor",
    "evolution_targets",
    "health",
    "learning_stats",
    "main",
    "metrics",
    "organs_bus_health",
    "promotion_active",
    "qa_self_check",
    "record_outcome",
    "register_learning_hooks",
    "register_promotion",
    "register_sizing_hook",
    "register_tool",
    "resolve_workers",
    "self_proof",
    "capability_matrix",
    "department_status",
    "doctor",
    "run_organs_bus_department",
    "specialist_registry",
    "speed_proof",
    "ORGANS_BUS_QUERY_ACTIONS",
    "format_organs_bus_query",
    "organs_bus_is_write",
    "organs_bus_query",
]
