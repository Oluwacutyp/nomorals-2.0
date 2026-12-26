"""SQLite identity spine: one durable record per person.

The system of record for *who* people are — closeness derived from the
owner's own actions, append-only notes/links/gifts/obligations, all
keyed off the same ``person_id``. Migrated from the JSON-backed
``nomorals.social.relationships`` tracker via
:func:`migrate_from_relationships`; that module is left untouched.

Stdlib only; sibling-relative imports only.
"""

from __future__ import annotations

from .insights import (closeness_distribution, duplicate_candidates,
                       fresh_closeness, neighbours, path_between,
                       reconnect_plan, relationship_graph)
from .migrate import migrate_from_relationships, migration_preview
from .service import PeopleService, people_config
from .store import PersonStore

__all__ = ["PeopleService", "PersonStore", "migrate_from_relationships",
           "migration_preview", "people_config",
           "closeness_distribution", "duplicate_candidates",
           "fresh_closeness", "neighbours", "path_between",
           "reconnect_plan", "relationship_graph"]

# -- wave-232 composed query (lazy: query.py reaches the service
# and department lazily, so importing the package stays cheap) --
_QUERY_NAMES = (
    "PEOPLE_QUERY_ACTIONS", "people_is_write",
    "people_query", "format_people_query",
)
__all__ += list(_QUERY_NAMES)


def __getattr__(name: str):
    """Lazy query surface (PEP 562)."""
    if name in _QUERY_NAMES:
        from . import query as _query

        return getattr(_query, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
