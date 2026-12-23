"""Memory namespaces with provenance — the shadow-store convergence.

Layering (wave 16 integrator): the implementation lives here in
core (L1), not in memory (L3). It is a stdlib-only leaf, and its
lowest consumer is the L1 organ bus (``nomorals.organs`` QA/proof
paths) — an L1 module importing ``nomorals.memory`` (L3) was an
upward violation. ``nomorals.memory.namespaces`` re-exports this
module unchanged, so the memory department remains the canonical
public surface and every existing import keeps working.

Wave 16: the system had private ``_MemoryDB`` classes (organs QA,
anime favorites proof) — anonymous in-memory SQLite handles with no
name, no owner, no provenance, invisible to the memory department.
They were not duplicate *capability* (an ephemeral Database-shaped
handle is exactly right for standalone proof), they were duplicate
*truth*: each defined its own shape and none could answer "whose
store is this, what is it for, what does it hold?".

This module is the canonical form. A :class:`NamespaceDB` is the same
ephemeral handle, now a named namespace under the memory department:

* ``namespace`` — dotted owner name (``organs.qa``, ``anime.favorites``,
  ``character:zara`` …), the identity recall/scope already uses.
* provenance — purpose, creator, parent namespace, creation time,
  recorded at birth and surfaced via :meth:`NamespaceDB.provenance`.
* a live registry (:func:`registered_namespaces`) so the manager's
  dashboard can see every ephemeral namespace in the process instead
  of each department hiding its own.
* the full Database query/execute shape (``execute``/``executemany``/
  ``query``/``query_one``) plus ``close`` and context-manager use —
  a strict superset of both old ``_MemoryDB`` shapes, so the old names
  survive as backwards-compatible aliases constructing namespaces.

Stdlib-only leaf in core (L1): departments at any layer may import
it without dragging the whole memory package along.
Nothing here restricts Devon: namespaces are bookkeeping for owner
sovereignty and debuggability, never a gate on what may be stored.
"""

from __future__ import annotations

import sqlite3
import threading
import time
import weakref
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

__all__ = [
    "MemoryNamespace",
    "NamespaceDB",
    "namespace_descriptor",
    "open_namespace",
    "registered_namespaces",
]


@dataclass(frozen=True)
class MemoryNamespace:
    """Identity + provenance of one named memory space."""

    name: str
    purpose: str = ""
    created_by: str = ""
    parent: str = ""
    created_at: float = field(default_factory=time.time)
    ephemeral: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "purpose": self.purpose,
            "created_by": self.created_by,
            "parent": self.parent,
            "created_at": self.created_at,
            "ephemeral": self.ephemeral,
        }


def namespace_descriptor(name: str, *, purpose: str = "",
                         created_by: str = "", parent: str = "",
                         ephemeral: bool = True) -> MemoryNamespace:
    """Mint a namespace descriptor (identity without a store)."""
    cleaned = str(name or "").strip()
    if not cleaned:
        raise ValueError("a memory namespace needs a name — anonymous "
                         "stores are exactly what convergence removes")
    return MemoryNamespace(name=cleaned, purpose=purpose,
                           created_by=created_by, parent=parent,
                           ephemeral=ephemeral)


#: Live ephemeral namespaces in this process, weakly held: a closed or
#: garbage-collected namespace leaves the registry on its own.
_REGISTRY: "weakref.WeakSet[NamespaceDB]" = weakref.WeakSet()
_REGISTRY_LOCK = threading.Lock()


def registered_namespaces() -> list[dict[str, Any]]:
    """Provenance of every live ephemeral namespace, name-sorted."""
    with _REGISTRY_LOCK:
        live = list(_REGISTRY)
    return sorted((db.provenance() for db in live),
                  key=lambda p: (p["name"], p["created_at"]))


class NamespaceDB:
    """Ephemeral in-memory SQLite DB owned by a named namespace.

    Database-shaped (``execute``/``executemany``/``query``/
    ``query_one``, commit-per-write semantics) so existing consumers
    of the old ``_MemoryDB`` handles run unchanged, plus provenance,
    table inventory and an honest ``close``.
    """

    path = None  # ephemeral: no file, by construction

    def __init__(self, namespace: str | MemoryNamespace = "memory.ephemeral",
                 *, purpose: str = "", created_by: str = "",
                 parent: str = "") -> None:
        if isinstance(namespace, MemoryNamespace):
            self.namespace = namespace
        else:
            self.namespace = namespace_descriptor(
                namespace, purpose=purpose, created_by=created_by,
                parent=parent, ephemeral=True)
        self._conn = sqlite3.connect(":memory:",
                                     check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        self._closed = False
        with _REGISTRY_LOCK:
            _REGISTRY.add(self)

    # ── Database shape ────────────────────────────────────────────────
    def execute(self, sql: str,
                params: Sequence[Any] = ()) -> sqlite3.Cursor:
        """Execute one statement and commit (Database semantics)."""
        with self._lock:
            cur = self._conn.execute(sql, tuple(params))
            self._conn.commit()
            return cur

    def executemany(self, sql: str,
                    rows: Iterable[Sequence[Any]]) -> sqlite3.Cursor:
        """Execute a batch and commit."""
        with self._lock:
            cur = self._conn.executemany(sql, [tuple(r) for r in rows])
            self._conn.commit()
            return cur

    def query(self, sql: str,
              params: Sequence[Any] = ()) -> list[dict[str, Any]]:
        """Return every row as a dict."""
        with self._lock:
            cur = self._conn.execute(sql, tuple(params))
            rows = [dict(row) for row in cur.fetchall()]
            self._conn.commit()
            return rows

    def query_one(self, sql: str,
                  params: Sequence[Any] = ()) -> dict[str, Any] | None:
        """Return the first row as a dict, or None."""
        rows = self.query(sql, params)
        return rows[0] if rows else None

    # ── provenance / inventory ────────────────────────────────────────
    def provenance(self) -> dict[str, Any]:
        """Who this namespace is and what it currently holds."""
        info = self.namespace.to_dict()
        info["closed"] = self._closed
        info["tables"] = self.tables()
        return info

    def tables(self) -> dict[str, int]:
        """Table name → row count (the namespace's live inventory)."""
        if self._closed:
            return {}
        try:
            names = [str(r["name"]) for r in self.query(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        except Exception:  # noqa: BLE001 — inventory never breaks a caller
            return {}
        counts: dict[str, int] = {}
        for name in names:
            try:
                row = self.query_one(
                    f'SELECT COUNT(*) AS n FROM "{name}"')
                counts[name] = int(row["n"]) if row else 0
            except Exception:  # noqa: BLE001
                counts[name] = -1  # present but unreadable: say so
        return counts

    def stats_snapshot(self) -> dict[str, Any]:
        return {"namespace": self.namespace.name,
                "tables": self.tables(), "closed": self._closed}

    # ── lifecycle ─────────────────────────────────────────────────────
    def close(self) -> None:
        """Close and leave the registry. Idempotent."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            try:
                self._conn.close()
            finally:
                with _REGISTRY_LOCK:
                    _REGISTRY.discard(self)

    def __enter__(self) -> "NamespaceDB":
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()


def open_namespace(name: str, *, purpose: str = "",
                   created_by: str = "",
                   parent: str = "") -> NamespaceDB:
    """Open an ephemeral namespace DB under the memory department."""
    return NamespaceDB(name, purpose=purpose, created_by=created_by,
                       parent=parent)
