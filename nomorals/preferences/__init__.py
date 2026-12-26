"""Cross-domain taste — descriptors as data, weights learned from signals.

See :mod:`nomorals.preferences.store` (descriptors + storage),
:mod:`nomorals.preferences.adapters` (domain -> descriptor passthroughs),
:mod:`nomorals.preferences.domain_adapters` (real consumer shapes ->
axes), :mod:`nomorals.preferences.feedback` (signals in, ranking out),
:mod:`nomorals.preferences.reader` (learned taste read back by music /
search ranking), :mod:`nomorals.preferences.service` (the one surface
chat, CLI and the brain tool share), and
:mod:`nomorals.preferences.config` (``NM_PREFS_*`` knobs, no caps).
"""

from __future__ import annotations

from .adapters import (
    Adapter,
    DescriptorAdapter,
    PassthroughAdapter,
    get_adapter,
    list_adapters,
    register_adapter,
    reset_adapters,
)
from .domain_adapters import (
    BooksAdapter,
    MediaAdapter,
    MusicAdapter,
    SearchAdapter,
    ensure_domain_adapters,
)
from .feedback import (
    APPROVE_WEIGHT,
    DISAPPROVE_WEIGHT,
    learn_from_representation,
    record_signal,
    score_item,
    suggest,
    suggest_ranked,
)
from .reader import preference_score, rank_candidates, score_adjustment
from .service import PreferencesService, default_service, parse_pairs
from .store import DOMAIN_DESCRIPTORS, PreferenceStore, extract_axis_values

__all__ = [
    "DOMAIN_DESCRIPTORS",
    "PreferenceStore",
    "extract_axis_values",
    "Adapter",
    "DescriptorAdapter",
    "PassthroughAdapter",
    "register_adapter",
    "get_adapter",
    "list_adapters",
    "reset_adapters",
    "MusicAdapter",
    "MediaAdapter",
    "SearchAdapter",
    "BooksAdapter",
    "ensure_domain_adapters",
    "APPROVE_WEIGHT",
    "DISAPPROVE_WEIGHT",
    "record_signal",
    "suggest",
    "suggest_ranked",
    "score_item",
    "learn_from_representation",
    "rank_candidates",
    "score_adjustment",
    "preference_score",
    "PreferencesService",
    "default_service",
    "parse_pairs",
]


# -- department corporation surface (lazy: importing the package
# must stay cheap; the lanes/learning organ loads on first use) --
_DEPARTMENT_NAMES = (
    "CAPABILITIES", "SPECIALISTS", "TOOL_SPEC",
    "PreferencesPipeline", "batch_rank", "batch_record",
    "capability_matrix", "department_status", "doctor", "health",
    "learning_stats", "metrics", "preferences_sizing",
    "qa_self_check", "record_preferences_outcome",
    "run_preferences_department", "self_test",
    "specialist_registry", "speed_proof", "synthetic_taste",
    "teach_and_rank",
)
__all__ += list(_DEPARTMENT_NAMES)

# -- wave-229 composed query (lazy: query.py reaches the service
# and department lazily, so importing the package stays cheap) --
_QUERY_NAMES = (
    "PREFERENCES_QUERY_ACTIONS", "preferences_is_write",
    "preferences_query", "format_preferences_query",
)
__all__ += list(_QUERY_NAMES)


def __getattr__(name: str):
    """Lazy department/query surface (PEP 562)."""
    if name in _DEPARTMENT_NAMES:
        from . import department as _department

        return getattr(_department, name)
    if name in _QUERY_NAMES:
        from . import query as _query

        return getattr(_query, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
