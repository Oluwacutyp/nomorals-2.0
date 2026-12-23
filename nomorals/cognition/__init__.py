"""Trajectory learning: what worked, what failed, and how recently.

This package learns from Devon's own execution outcomes so callers
(e.g. the LLM broker) can route a task to the model / skill / tool that
has actually been succeeding at it *lately*.

Design notes:

- Everything is SQLite-backed with the same pattern as
  :mod:`nomorals.os.session` (``Database`` + ``_DDL`` + ``RLock``).
- Layer rule: L3 — only :mod:`nomorals.core` (layer 1) and
  :mod:`nomorals.storage` (layer 2) are imported.
- The corporation around the specialists (catalog, parallel batch
  lanes, metrics, learning, QA, standalone proof) lives in
  :mod:`nomorals.cognition.department`; standalone:
  ``python -m nomorals.cognition demo|doctor|health|json``.
- No priors are fabricated: an empty store reports a 0.5 success
  rate ("unknown") rather than 0.0 ("known-bad"), and all cluster
  listings come back empty.
"""

from typing import Any

from .failure_kb import FailureKB
from .surfaces import (
    cognition_action,
    register_cognition_tick,
    render_cognition_reply,
)
from .trajectories import (
    TrajectoryStore,
    cluster_key_for,
    exception_class_of,
    normalize_error,
    wilson_interval,
    wilson_lower,
)

__all__ = [
    # department corporation (lazy: department.py stays off the
    # import path until asked for)
    "DEPARTMENT",
    "SPECIALISTS",
    "TOOL_SPEC",
    "CognitionLedger",
    "catalog",
    "cognition_health",
    "dispatch_batch",
    "doctor",
    "learning_stats",
    "metrics",
    "qa_self_check",
    "record_outcome",
    "register_tool",
    "self_proof",
    "TrajectoryStore",
    "FailureKB",
    "cognition_action",
    "register_cognition_tick",
    "render_cognition_reply",
    "normalize_error",
    "cluster_key_for",
    "exception_class_of",
    "wilson_lower",
    "wilson_interval",
]


_DEPARTMENT_EXPORTS = frozenset({
    "DEPARTMENT", "SPECIALISTS", "TOOL_SPEC", "CognitionLedger",
    "catalog", "cognition_health", "dispatch_batch", "doctor",
    "learning_stats", "metrics", "qa_self_check", "record_outcome",
    "register_tool", "self_proof",
})


def __getattr__(name: str) -> Any:
    if name in _DEPARTMENT_EXPORTS:
        from . import department

        return getattr(department, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(__all__)
