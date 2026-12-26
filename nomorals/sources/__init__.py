"""Software sources: external-software catalogues Devon can query.

First organ: :mod:`nomorals.sources.software` — the AlternativeTo
software-alternatives catalogue (52-websites site #4).

Second organ: :mod:`nomorals.sources.watchtower` — the outward
outage watch (52-websites site #45, Downdetector).

Third organ: :mod:`nomorals.sources.learning` — the free-learning
collection (52-websites site #12, OpenCulture).

Corporation layer: :mod:`nomorals.sources.store` (durable stores,
lanes, metrics, learning) + :mod:`nomorals.sources.department`
(registry, health, parallel refresh, standalone proof).
"""

from __future__ import annotations

from typing import Any as _Any

from .learning import (
    CollectionEntry,
    LearningCollection,
    LiveLearningSearch,
    check_entry,
    format_learning_reply,
    learn_free,
    refresh_health,
)
from .software import (
    AlternativeEdge,
    AlternativeToSource,
    SoftwareCatalog,
    SoftwareRecord,
)

# Corporation symbols load lazily (PEP 562): importing the package
# stays fast and `python -m nomorals.sources.department` stays clean.
_LAZY_EXPORTS = {
    "SOURCES_SPECIALISTS": ("department", "SPECIALISTS"),
    "refresh_all": ("department", "refresh_all"),
    "sources_department_main": ("department", "main"),
    "sources_health": ("department", "sources_health"),
    "sources_qa_self_check": ("department", "qa_self_check"),
    "sources_learning_stats": ("store", "learning_stats"),
    "sources_metrics": ("store", "metrics"),
    "sources_parallel_map": ("store", "parallel_map"),
    "sources_record_outcome": ("store", "record_outcome"),
}


def __getattr__(name: str) -> _Any:
    if name in _LAZY_EXPORTS:
        import importlib

        module_name, attr = _LAZY_EXPORTS[name]
        module = importlib.import_module(f".{module_name}", __package__)
        return getattr(module, attr)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

from .watchtower import (
    Incident,
    ProbeBaseline,
    ProbeSample,
    Verdict,
    WatchTarget,
    WatchtowerStore,
    watchtower_health,
)

__all__ = [
    "SOURCES_SPECIALISTS",
    "refresh_all",
    "sources_department_main",
    "sources_health",
    "sources_learning_stats",
    "sources_metrics",
    "sources_parallel_map",
    "sources_qa_self_check",
    "sources_record_outcome",
    "AlternativeEdge",
    "AlternativeToSource",
    "SoftwareCatalog",
    "SoftwareRecord",
    "CollectionEntry",
    "LearningCollection",
    "LiveLearningSearch",
    "check_entry",
    "format_learning_reply",
    "learn_free",
    "refresh_health",
    "Incident",
    "ProbeBaseline",
    "ProbeSample",
    "Verdict",
    "WatchTarget",
    "WatchtowerStore",
    "watchtower_health",
]
