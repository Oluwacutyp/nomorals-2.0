"""SQLite identity spine: one durable record per person.

The system of record for *who* people are — closeness derived from the
owner's own actions, append-only notes/links/gifts/obligations, all
keyed off the same ``person_id``. Migrated from the JSON-backed
``nomorals.social.relationships`` tracker via
:func:`migrate_from_relationships`; that module is left untouched.

Stdlib only; sibling-relative imports only.
"""

from __future__ import annotations

from .insights import (
                       closeness_distribution,
                       duplicate_candidates,
                       fresh_closeness,
                       neighbours,
                       path_between,
                       reconnect_plan,
                       relationship_graph,
)
from .migrate import migrate_from_relationships, migration_preview
from .service import PeopleService, people_config
from .store import PersonStore

__all__ = ["PeopleService", "PersonStore", "migrate_from_relationships",
           "migration_preview", "people_config",
           "closeness_distribution", "duplicate_candidates",
           "fresh_closeness", "neighbours", "path_between",
           "reconnect_plan", "relationship_graph"]
