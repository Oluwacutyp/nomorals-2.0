"""Memory manager: the unified façade.

Implements the four cooperating stores described in ARCHITECTURE.md §6 —
episodic, semantic, working, and the consolidation loop — as classes in this
module rather than four files, because they share the same record type, the same
scoring function, and the same index, and splitting them added import churn
without adding clarity.

Public surface used by agents:

    memory.remember(text, kind="fact", importance=0.8)
    memory.recall("what did we decide about X", limit=8)
    memory.build_context(goal, budget_tokens=4000)
    memory.consolidate()
"""

from __future__ import annotations

import hashlib
import json
import math
import time
from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

from ..core.errors import classify
from ..core.ids import new_id
from ..core.limits import register_cap
from ..core.logging_setup import get_logger
from ..core.text import approx_token_count, chunk_text, dedupe_by_simhash, summarize
from ..llm.brain import brain_for
from ..storage.db import Database
from ..storage.fts import FTSIndex
from ..storage.repository import Repository
from ..storage.vectors import VectorStore
from .base import (
    DEFAULT_WEIGHTS,
    TRUSTED,
    UNTRUSTED,
    MemoryKind,
    MemoryRecord,
    normalize_scores,
    trust_reason,
)
from .cadence import maintenance_status as _maintenance_cadence_status
from .cadence import status as _cadence_status
from .convergence import canonical_surface, normalize_strategy
from .embeddings import Embedder
from .failures import record_failure
from .learning import record_outcome as _record_outcome
from .namespaces import MemoryNamespace, namespace_descriptor
from .scopes import normalize_scope, record_matches_scope, scope_tag
from .vector_backends import (
    VectorBackend,
    adapt_vector_backend,
    select_vector_backend,
)

__all__ = ["CoreBlocks", "MemoryManager", "RecallResult",
           "ScopedMemoryView"]


#: Default char limit per core block (the Letta default is 2000 chars).
#: ``NM_MEMORY_MANAGER_CORE_BLOCK_LIMIT``; 0 = unlimited (core blocks
#: hold any length — the setting already maps 0 to unlimited).
CORE_BLOCK_LIMIT = register_cap(
    "NM_MEMORY_MANAGER_CORE_BLOCK_LIMIT", 2000, area="memory",
    what="default char limit per memory core block")


#: Unlimited-recall sentinel: a recall ``limit`` of 0 means "rank
#: everything" (``memory.recall_limit``, 0 = unlimited), but the lanes
#: below take the limit literally (``[:0]`` / ``LIMIT 0`` return
#: nothing), so 0 is translated to this bound at the top of
#: :meth:`MemoryManager.recall` and :meth:`MemoryManager._recent`.
#: 10**9 rows is effectively unbounded for a memory store — the same
#: sentinel the fetch further down this file already uses.
_UNLIMITED_LIMIT = 10 ** 9


class CoreBlocks:
    """Letta-style self-editing core memory: pinned blocks, always in context.

    Archival memory is the recall side (searchable, huge). Core blocks are
    the working side: small named blocks the agent itself reads and writes
    across sessions — ``persona`` (who Devon is), ``user`` (who the owner
    is), ``context`` (what's live right now). Each block has a hard char
    limit; when a block fills, ``memory_pressure()`` tells the agent to
    summarize or archive — the OS "memory pressure" signal from MemGPT.

    Persisted in ``memory_core_blocks``. Never raises: a broken block
    store degrades to an empty workspace, never to a broken reply.

    Usage (agent tools):
        blocks = manager.core_blocks
        blocks.replace("user", "Owner's name is death; timezone WAT.")
        blocks.insert("context", "Morning pulse: markets green.")
        blocks.render()          # → inject into the system prompt
        blocks.memory_pressure() # → {"pressured": False, "blocks": {...}}
    """

    #: Canonical block names; agents may add their own.
    PERSONA = "persona"
    USER = "user"
    CONTEXT = "context"

    def __init__(self, db: Any, *, limit: int = CORE_BLOCK_LIMIT) -> None:
        self._db = db
        self.limit = max(1, int(limit))
        try:
            db.execute(
                """CREATE TABLE IF NOT EXISTS memory_core_blocks (
                       name TEXT PRIMARY KEY,
                       text TEXT NOT NULL DEFAULT '',
                       updated_at REAL NOT NULL DEFAULT 0
                   )""")
        except Exception:  # noqa: BLE001
            _log.debug("core blocks schema init failed", exc_info=True)

    def _table(self):
        """The seam-backed table (Mongo P3), or None on the SQLite
        default, where the native statements below run unchanged."""
        from ..storage.rowstore import attached_rows
        return attached_rows(self._db, "memory_core_blocks")

    # -- reads ------------------------------------------------------------

    def get(self, name: str) -> str:
        """Block text, "" when unset or the store is broken."""
        try:
            table = self._table()
            if table is not None:
                row = table.get((name or "").strip().lower())
                return str(row["text"]) if row else ""
            cur = self._db.execute(
                "SELECT text FROM memory_core_blocks WHERE name = ?",
                ((name or "").strip().lower(),))
            row = cur.fetchone()
            if row is None:
                return ""
            return str(row[0] if not hasattr(row, "keys") else row["text"])
        except Exception as exc:  # noqa: BLE001
            record_failure("memory.core_get", exc)
            return ""

    def all(self) -> dict[str, str]:
        """Every block as name → text."""
        try:
            table = self._table()
            if table is not None:
                return {str(r["name"]): str(r["text"]) for r in table.all()}
            rows = self._db.execute(
                "SELECT name, text FROM memory_core_blocks").fetchall()
            out = {}
            for r in rows:
                if hasattr(r, "keys"):
                    out[str(r["name"])] = str(r["text"])
                else:
                    out[str(r[0])] = str(r[1])
            return out
        except Exception as exc:  # noqa: BLE001
            record_failure("memory.core_all", exc)
            return {}

    def exists(self, name: str) -> bool:
        return self.get(name) != ""

    # -- writes -----------------------------------------------------------

    def replace(self, name: str, text: str) -> dict[str, Any]:
        """Overwrite a block (Letta ``memory_replace``)."""
        return self._write((name or "").strip().lower(), text or "",
                           mode="replace")

    def insert(self, name: str, text: str) -> dict[str, Any]:
        """Append to a block (Letta ``memory_insert``); creates when unset."""
        return self._write((name or "").strip().lower(), text or "",
                           mode="insert")

    def rethink(self, name: str, text: str) -> dict[str, Any]:
        """Rewrite a block in condensed form (Letta ``memory_rethink``).

        Same as replace, but records that the block was deliberately
        consolidated — the caller is expected to have compressed the
        content, not just edited it.
        """
        result = self._write((name or "").strip().lower(), text or "",
                             mode="rethink")
        result["rethink"] = True
        return result

    def clear(self, name: str) -> bool:
        """Empty a block. True on success."""
        try:
            table = self._table()
            if table is not None:
                table.delete((name or "").strip().lower())
                return True
            self._db.execute(
                "DELETE FROM memory_core_blocks WHERE name = ?",
                ((name or "").strip().lower(),))
            return True
        except Exception as exc:  # noqa: BLE001
            record_failure("memory.core_clear", exc)
            return False

    def _write(self, name: str, text: str, mode: str) -> dict[str, Any]:
        result: dict[str, Any] = {"ok": False, "name": name, "mode": mode,
                                  "chars": 0, "truncated": False}
        if not name:
            result["error"] = "block name required"
            return result
        try:
            if mode == "insert":
                text = (self.get(name) + "\n" + text).strip()
            truncated = False
            if len(text) > self.limit:
                text = text[:self.limit]
                truncated = True
            table = self._table()
            if table is not None:
                table.put({"name": name, "text": text,
                           "updated_at": time.time()})
            else:
                self._db.execute(
                    """INSERT INTO memory_core_blocks (name, text, updated_at)
                       VALUES (?,?,?)
                       ON CONFLICT(name) DO UPDATE SET
                         text=excluded.text, updated_at=excluded.updated_at""",
                    (name, text, time.time()))
            result.update(ok=True, chars=len(text), truncated=truncated,
                          pressure=self._pressure_for(name, len(text)))
            return result
        except Exception as exc:  # noqa: BLE001
            result["error"] = str(exc)
            return result

    # -- pressure & rendering ----------------------------------------------

    def _pressure_for(self, name: str, chars: int) -> dict[str, Any]:
        fill = min(1.0, chars / self.limit)
        return {"name": name, "chars": chars, "limit": self.limit,
                "fill": round(fill, 3),
                "pressured": fill >= 0.85,
                "signal": ("summarize or archive this block" if fill >= 0.85
                           else "ok")}

    def memory_pressure(self) -> dict[str, Any]:
        """The MemGPT memory-pressure signal: which blocks need attention.

        Returns ``{"pressured": bool, "blocks": {name: {...}}}``. The agent
        should summarize/archive any block with ``pressured=True``.
        """
        blocks = self.all()
        detail = {name: self._pressure_for(name, len(text))
                  for name, text in blocks.items()}
        return {"pressured": any(d["pressured"] for d in detail.values()),
                "blocks": detail}

    def render(self, *, names: Sequence[str] | None = None,
               style: str = "prompt") -> str:
        """Render blocks for injection into the system prompt.

        ``style="prompt"`` → headed sections; ``"compact"`` → one line
        per block. Empty blocks are skipped.
        """
        blocks = self.all()
        if names:
            wanted = {n.strip().lower() for n in names}
            blocks = {k: v for k, v in blocks.items() if k in wanted}
        blocks = {k: v for k, v in blocks.items() if v.strip()}
        if not blocks:
            return ""
        if style == "compact":
            return " | ".join(f"[{k}] {v[:120]}"
                              for k, v in blocks.items())
        parts = ["## Core memory (always true — the agent maintains these):"]
        for name, text in blocks.items():
            parts.append(f"### {name}\n{text}")
        return "\n\n".join(parts)

    def stats_snapshot(self) -> dict[str, Any]:
        blocks = self.all()
        return {"blocks": len(blocks),
                "chars": {k: len(v) for k, v in blocks.items()},
                "limit": self.limit,
                **self.memory_pressure()}


def _is_private(record: MemoryRecord) -> bool:
    """Prompt 11: the owner-marked privacy flag lives in metadata."""
    try:
        return bool((record.metadata or {}).get("private"))
    except Exception as exc:  # noqa: BLE001
        record_failure("memory.is_private", exc)
        return False


_log = get_logger(__name__)


def _explain_score(
    record: MemoryRecord,
    *,
    semantic: float = 0.0,
    lexical: float = 0.0,
    weights: dict[str, float] | None = None,
    half_life_seconds: float = 259200.0,
    now: float | None = None,
) -> tuple[float, dict[str, float]]:
    """``score_memory`` with its work shown.

    Returns ``(score, contributions)`` where the contributions are the four
    weighted signal terms — they sum to ``score`` (before recall-time
    adjustments like the session boost). The scoring math is identical to
    :func:`nomorals.memory.base.score_memory`; this exists so
    ``recall(..., explain=True)`` can trace the path without duplicating
    (and drifting from) the formula.
    """
    w = weights or DEFAULT_WEIGHTS
    total = sum(w.values()) or 1.0
    recency = record.recency(half_life_seconds, now)
    importance = max(0.0, min(1.0, record.importance + record.reinforcement()))
    semantic = max(0.0, min(1.0, max(-1.0, min(1.0, semantic))))
    lexical = max(0.0, min(1.0, lexical))
    contributions = {
        "recency": w.get("recency", 0.0) * recency / total,
        "importance": w.get("importance", 0.0) * importance / total,
        "semantic": w.get("semantic", 0.0) * semantic / total,
        "lexical": w.get("lexical", 0.0) * lexical / total,
    }
    score = max(0.0, min(1.0, sum(contributions.values())))
    # Full precision: the contributions must sum to the score exactly, so
    # rounding happens at display time, not here.
    return score, contributions


@dataclass
class RecallResult:
    records: list[MemoryRecord]
    query: str
    elapsed_ms: float = 0.0
    #: Which recall strategy produced this (wave 16 convergence:
    #: canonical/tiers/hybrid/total/deep, all dispatched inside the
    #: manager — one result shape whatever the strategy).
    strategy: str = "canonical"
    #: Strategy-specific extras (tier texts, fused hits, cross-chat
    #: lines, fallback notes) with provenance. Empty for canonical.
    strategy_result: dict[str, Any] = field(default_factory=dict)

    def __iter__(self):
        return iter(self.records)

    def __len__(self) -> int:
        return len(self.records)

    @property
    def texts(self) -> list[str]:
        return [r.content for r in self.records]

    def to_dict(self) -> dict[str, Any]:
        return {
            "query": self.query,
            "count": len(self.records),
            "elapsed_ms": round(self.elapsed_ms, 3),
            "strategy": self.strategy,
            "records": [r.to_dict() for r in self.records],
        }


class ScopedMemoryView:
    """A named namespace view into the canonical manager.

    Wave 16: shadow stores (character memory, department memories)
    are namespaces of the one MemoryManager, not parallel truths.
    The view forces its scope on every write/read and stamps
    namespace provenance into record metadata, while ranking, trust
    and tombstones stay the manager's. Nothing is restricted: the
    underlying manager remains fully reachable via ``.manager``.
    """

    def __init__(self, manager: "MemoryManager", scope: str, *,
                 purpose: str = "", created_by: str = "") -> None:
        self.manager = manager
        self.scope = normalize_scope(scope)
        if not self.scope:
            raise ValueError(
                "a scoped memory view needs a scope — anonymous "
                "namespaces are what convergence removes")
        self.namespace: MemoryNamespace = namespace_descriptor(
            self.scope, purpose=purpose, created_by=created_by,
            parent="memory", ephemeral=False)

    def remember(self, content: str, **kw: Any) -> str:
        metadata = dict(kw.pop("metadata", None) or {})
        metadata.setdefault("namespace", self.namespace.to_dict())
        kw["scope"] = self.scope
        return self.manager.remember(content, metadata=metadata, **kw)

    def recall(self, query: str, **kw: Any) -> RecallResult:
        kw["scope"] = self.scope
        return self.manager.recall(query, **kw)

    def provenance(self) -> dict[str, Any]:
        return {**self.namespace.to_dict(),
                "backend": self.manager.semantic.name,
                "space": self.manager._embed_space()}


class MemoryManager:
    """Episodic + semantic + working memory with consolidation.

    Storage disposition (Mongo program P4): the recall core is
    SQLite-PINNED by design — see
    :data:`nomorals.storage.carry.PINNED_DOMAINS` (``memory-recall``).
    A remember() lands the memories row, the vector embedding and
    the FTS5 entry in one transaction, with the lexical lane keyed
    on the SQLite rowid; this manager therefore always works over
    the SQLite ``Database`` handle, whatever document backend the
    rest of Devon runs on, and never reads its tables from the seam.
    """

    #: The rung this organ is pinned to (P4); surfaced for status
    #: checks that must tell pinned apart from unported.
    STORAGE_PIN = "sqlite"

    def __init__(
        self,
        context: Any,
        *,
        embedder: Embedder | None = None,
        weights: dict[str, float] | None = None,
        vector_backend: str | Any | None = None,
        two_tier: Any | None = None,
    ) -> None:
        """``vector_backend`` selects the semantic-recall vector store:

        ``"auto"`` (default) takes the first available backend in quality
        order — sqlite-vec → usearch → legacy — so a box with ``sqlite-vec``
        installed gets exact in-database KNN and every other box keeps the
        zero-dependency legacy store. A named backend that is not installed
        fails fast with the ``pip install`` command. ``"legacy"`` pins the
        historical behaviour exactly. A store *instance* (a
        ``VectorBackend``, ``storage.vectors.VectorStore`` or wisdom
        ``VectorIndex``) is adapted under the one backend contract —
        every vector store serving recall honours the embedder-space
        tags, none is a parallel truth (wave 16 convergence).

        ``two_tier`` optionally attaches a ``TwoTierMemory`` specialist
        for the ``tiers`` recall strategy; without it the strategy
        runs over the manager's own records.
        """
        self.context = context
        self.db: Database = context.db
        settings = getattr(context, "settings", None)
        memory_settings = getattr(settings, "memory", None) if settings else None

        self.limit = getattr(memory_settings, "recall_limit", 12) if memory_settings else 12
        self.context_budget = (
            getattr(memory_settings, "context_budget_tokens", 6000) if memory_settings else 6000
        )
        self.half_life = (
            float(getattr(memory_settings, "decay_half_life_hours", 72.0)) * 3600.0
            if memory_settings
            else 259200.0
        )
        self.forget_threshold = (
            float(getattr(memory_settings, "forget_threshold", 0.02)) if memory_settings else 0.02
        )
        self.consolidate_every = (
            int(getattr(memory_settings, "consolidate_on_pressure", 5000)) if memory_settings else 5000
        )
        self.memory_settings = memory_settings
        self.weights = dict(weights or (memory_settings.weights if memory_settings else DEFAULT_WEIGHTS))
        self._weight_audit_memory: list[dict[str, Any]] = []
        self.weights = self._sanitize_weights(self.weights)

        self.repo = Repository(self.db, "memories", json_columns=("metadata",))
        self.vectors = VectorStore(self.db)
        # storage.fts is the install-wide FTS switch: off = the index
        # is never written or searched (FTSIndex.available=False is
        # its designed disabled state), recall falls to other lanes.
        _fts_on = bool(getattr(getattr(settings, "storage", None),
                               "fts", True))
        self.fts = FTSIndex(self.db, "memories_fts", columns=["content"],
                            available=_fts_on and None)
        # Semantic-recall substrate. The legacy store instance is shared with
        # the backend when "legacy" is selected, so introspection stays coherent.
        if vector_backend is None or isinstance(vector_backend, str):
            self.semantic: VectorBackend = select_vector_backend(
                self.db,
                preference=vector_backend or "auto",
                owner_type="memory",
                vectors=self.vectors,
            )
        else:
            self.semantic = adapt_vector_backend(
                vector_backend, db=self.db, owner_type="memory")
        #: Attached two-tier specialist for the tiers strategy (or None).
        self.two_tier = two_tier
        self.embedder = embedder or Embedder(
            provider=getattr(getattr(settings, "embedding", None), "provider", "auto") if settings else "auto",
            model=getattr(getattr(settings, "embedding", None), "model", "") if settings else "",
            dimensions=getattr(getattr(settings, "embedding", None), "dimensions", 512) if settings else 512,
            router=getattr(context, "router", None),
        )
        self.stats = {"remembered": 0, "recalls": 0, "consolidations": 0, "forgotten": 0}
        #: Letta-style self-editing core blocks (pinned in-context memory).
        _core_chars = int(self._setting("core_block_chars", CORE_BLOCK_LIMIT) or 0)
        self.core_blocks = CoreBlocks(
            self.db, limit=_core_chars if _core_chars > 0 else 10**18)
        self.core_blocks.unlimited = _core_chars <= 0  # type: ignore[attr-defined]
        #: Hashing embedder for recall-time MMR diversification — content
        #: space, zero provider cost. Built lazily in _mmr_diversify.
        self._diversity_embedder: Embedder | None = None
        self._last_consolidation = 0.0
        #: Last consolidation report (from consolidate() or
        #: consolidate_additive()); surfaced by health().
        self._last_consolidation_report: dict[str, Any] = {}
        #: Last build_context outcome: how many ranked records the
        #: context budget kept vs held back, and the budget that
        #: decided it; surfaced by stats_snapshot(). Before this, a
        #: record that didn't fit was skipped with no trace anywhere.
        self._last_context_recall: dict[str, int] = {}
        #: Degraded-recall events: (timestamp, lane, reason). Bounded so a
        #: long-running process can't grow it without limit.
        self._health_events: list[dict[str, Any]] = []
        # Trust provenance columns (migration 82) — belt and braces for DBs
        # that were created without running migrations. Never raises.
        self._ensure_trust_columns()
        # Governance tables (migration 93): tombstones + weight audit.
        self._ensure_governance_tables()
        # Reflector-tuned weights survive restart when weight_persist.
        if bool(self._setting("weight_persist", True)):
            persisted = self._load_persisted_weights()
            if persisted:
                self.weights = self._sanitize_weights(persisted)

    def _embed_space(self) -> str:
        """Space tag of the embedder's most recent batch ("" if the
        embedder does not track spaces). Stored vectors carry this tag
        and semantic search filters on it, so hashing-fallback vectors
        are never cosine-compared against provider vectors."""
        return getattr(self.embedder, "last_space", "") or ""

    def _note_health_event(self, lane: str, reason: str) -> None:
        """Record a degraded-path event for health(). Never raises."""
        try:
            self._health_events.append(
                {"at": time.time(), "lane": lane, "reason": str(reason)[:300]}
            )
            del self._health_events[:-50]
        except Exception as exc:  # noqa: BLE001
            record_failure("memory.note_health_event", exc)

    def _ensure_trust_columns(self) -> None:
        """Make sure ``memories`` has the trust/session_id columns.

        Migration 82 covers migrated DBs; this covers hand-built ones
        (tests, older snapshots). Never raises.
        """
        try:
            columns = {c["name"] for c in self.db.table_info("memories")}
            for name in ("trust", "session_id"):
                if name not in columns:
                    self.db.execute(
                        f"ALTER TABLE memories ADD COLUMN {name} TEXT NOT NULL DEFAULT ''"
                    )
        except Exception as exc:  # noqa: BLE001
            record_failure("memory.ensure_trust_columns", exc)

    # ── governance settings ──────────────────────────────────────────────
    def _setting(self, name: str, default: Any) -> Any:
        ms = getattr(self, "memory_settings", None)
        return getattr(ms, name, default) if ms is not None else default

    def _mode(self, name: str, default: str, allowed: Any) -> str:
        val = str(self._setting(name, default) or default).strip().lower()
        return val if val in allowed else default

    def _ensure_governance_tables(self) -> None:
        """Tombstone + weight-audit tables (migration 93 covers migrated
        DBs; this covers hand-built ones). Never raises."""
        try:
            self.db.execute(
                """CREATE TABLE IF NOT EXISTS memory_tombstones (
                       id TEXT PRIMARY KEY,
                       kind TEXT NOT NULL DEFAULT '',
                       content TEXT,
                       content_hash TEXT NOT NULL DEFAULT '',
                       importance REAL NOT NULL DEFAULT 0.5,
                       source TEXT NOT NULL DEFAULT '',
                       origin TEXT NOT NULL DEFAULT '',
                       trust TEXT NOT NULL DEFAULT '',
                       session_id TEXT NOT NULL DEFAULT '',
                       tags TEXT NOT NULL DEFAULT '',
                       agent TEXT NOT NULL DEFAULT '',
                       metadata TEXT NOT NULL DEFAULT '{}',
                       created_at REAL NOT NULL DEFAULT 0,
                       forgotten_at REAL NOT NULL DEFAULT 0,
                       reason TEXT NOT NULL DEFAULT '',
                       actor TEXT NOT NULL DEFAULT '',
                       superseded_by TEXT NOT NULL DEFAULT '',
                       mode TEXT NOT NULL DEFAULT 'archive'
                   )""")
            self.db.execute(
                """CREATE TABLE IF NOT EXISTS memory_weight_audit (
                       id INTEGER PRIMARY KEY AUTOINCREMENT,
                       at REAL NOT NULL DEFAULT 0,
                       actor TEXT NOT NULL DEFAULT '',
                       reason TEXT NOT NULL DEFAULT '',
                       mode TEXT NOT NULL DEFAULT '',
                       before_weights TEXT NOT NULL DEFAULT '{}',
                       after_weights TEXT NOT NULL DEFAULT '{}',
                       requested TEXT NOT NULL DEFAULT '{}',
                       rejected TEXT NOT NULL DEFAULT '{}'
                   )""")
            self.db.execute(
                """CREATE TABLE IF NOT EXISTS memory_archive (
                       id TEXT PRIMARY KEY,
                       kind TEXT NOT NULL DEFAULT '',
                       content TEXT NOT NULL DEFAULT '',
                       importance REAL NOT NULL DEFAULT 0.5,
                       metadata TEXT NOT NULL DEFAULT '{}',
                       archived_at REAL NOT NULL DEFAULT 0,
                       reason TEXT NOT NULL DEFAULT '',
                       superseded_by TEXT NOT NULL DEFAULT ''
                   )""")
        except Exception as exc:  # noqa: BLE001
            record_failure("memory.ensure_governance_tables", exc)

    def _trust_for(self, source: str, origin: str,
                   explicit: str = "") -> tuple[str, str]:
        return trust_reason(
            source, origin, explicit,
            mode=self._mode("trust_mode", "strict",
                            ("strict", "legacy", "explicit", "permissive")),
            explicit_mode=self._mode(
                "trust_explicit_mode", "honor",
                ("honor", "ignore", "downgrade-only")),
            trusted_sources=self._setting("trusted_sources", []) or [])

    # ── write path ───────────────────────────────────────────────────────────
    def remember(
        self,
        content: str,
        *,
        kind: str = MemoryKind.EPISODE,
        importance: float = 0.5,
        source: str = "",
        agent: str = "",
        metadata: dict[str, Any] | None = None,
        ttl_seconds: float = 0.0,
        index: bool = True,
        tags: Any = "",
        origin: str = "",
        trust: str = "",
        session_id: str = "",
        scope: str = "",
        embed_text: str | None = None,
    ) -> str:
        """Store a memory and index it for both vector and lexical recall.

        The owner decides what is remembered — no content-based refusals.
        Use ``mark_private`` / the ``private`` metadata flag when a record
        should stay out of model context.

        ``scope`` (e.g. ``"project:devon-arena"``) puts the record in a
        named memory space: ``recall(scope=...)`` sees that space plus
        global records, and never records scoped to another space.  Empty
        (default) = global, visible everywhere.

        ``embed_text`` overrides what the vector lane embeds while the
        stored/displayed content stays ``content`` — the contextual-
        chunking hook (document header + chunk embeds better than the
        chunk alone).

        Trust provenance (mem-false-fact hardening): ``trust`` is
        ``"trusted"`` or ``"untrusted"``; when empty it is derived from
        ``source``/``origin`` — tool output and other external sources
        default to untrusted, direct user input defaults to trusted.
        Untrusted records are downranked at recall time and untrusted
        preferences are flagged, never applied silently.
        """
        content = (content or "").strip()
        if not content:
            _record_outcome("remember", False,
                            detail="empty content: nothing stored")
            return ""
        now = time.time()
        record_id = new_id()
        origin = (origin or "").strip()
        _max_tags = int(self._setting("max_tags", 0) or 0)
        tag_str = join_tags(tags, max_tags=_max_tags)
        scope_name = normalize_scope(scope)
        if scope_name:
            # the scope tag leads so the 8-tag cap never drops the space
            # marker — a scoped record that loses its scope tag leaks.
            tag_str = (join_tags([scope_tag(scope_name), tag_str],
                                 max_tags=_max_tags)
                       if tag_str else scope_tag(scope_name))
        _trust_value, _trust_reason = self._trust_for(source, origin, trust)
        _metadata = dict(metadata or {})
        _metadata.setdefault("provenance", {
            "source": source, "origin": origin, "agent": agent,
            "trust": _trust_value, "trust_reason": _trust_reason,
            "trust_mode": self._mode(
                "trust_mode", "strict",
                ("strict", "legacy", "explicit", "permissive")),
            "scope": scope_name, "recorded_at": now,
        })
        row = {
            "id": record_id,
            "kind": kind,
            "content": content,
            "importance": max(0.0, min(1.0, importance)),
            "salience": max(0.0, min(1.0, importance)),
            "decay": 1.0,
            "access_count": 0,
            "last_access": 0.0,
            "source": source,
            "agent": agent,
            "tags": tag_str,
            "origin": origin,
            "trust": _trust_value,
            "session_id": (session_id or origin).strip(),
            "created_at": now,
            "updated_at": now,
            "expires_at": now + ttl_seconds if ttl_seconds else None,
            "metadata": _metadata,
        }
        vector = None
        if index:
            # Embedding is slow (model server / router round-trip) and must
            # NOT run inside the transaction: with the write agents
            # an open transaction serializes every other writer. Embed
            # first; if it raises, nothing is stored — the same outcome as
            # the rollback the old code got.
            vector = self.embedder.embed(embed_text or content)
        space = self._embed_space()
        with self.db.transaction():
            # Must go through the Repository: it owns the JSON encoding for the
            # metadata column. A raw db.insert() hands sqlite a dict and blows up.
            self.repo.create(row, commit=False)
            if index:
                # Contextual chunking: the vector lane may see a richer
                # text (e.g. document header + chunk) than the stored
                # content. Lexical FTS always indexes the raw content.
                embedding_id = self.semantic.put(
                    vector, record_id, space=space)
                self.db.execute(
                    "UPDATE memories SET embedding_id = ? WHERE id = ?", (embedding_id, record_id)
                )
                self._index_text(record_id, content)
        self.stats["remembered"] += 1
        _record_outcome("remember", True,
                        detail=f"stored kind={kind} indexed={index}")
        if self.repo.count() >= self.consolidate_every and (now - self._last_consolidation) > 60:
            # ADDITIVE only: the destructive consolidate() (simhash dedupe
            # + forget_below) deletes memories, so it stays explicit and
            # human-invoked — the owner's "forget only on explicit
            # command" rule. The automatic path distils durable facts
            # without deleting anything.
            self.consolidate_additive()
        return record_id

    def remember_many(
        self, items: Iterable[tuple[str, str]], *, source: str = "",
        scope: str = "", **kw: Any
    ) -> list[str]:
        """Bulk write as ``(content, kind)`` pairs, indexed in one pass.

        ``scope`` puts every record in the batch into one named memory
        space (see :meth:`remember`).
        """
        materialized = [(c.strip(), k) for c, k in items if c and c.strip()]
        if not materialized:
            _record_outcome("remember_many", False,
                            detail="empty batch: nothing stored")
            return []
        now = time.time()
        ids = [new_id() for _ in materialized]
        scope_name = normalize_scope(scope)
        batch_tags = join_tags(kw.get("tags", ""),
                               max_tags=int(self._setting("max_tags", 0) or 0))
        if scope_name:
            batch_tags = (join_tags([scope_tag(scope_name), batch_tags])
                          if batch_tags else scope_tag(scope_name))
        rows = [
            {
                "id": ids[i], "kind": kind, "content": content,
                "importance": kw.get("importance", 0.5), "salience": kw.get("importance", 0.5),
                "decay": 1.0, "access_count": 0, "last_access": 0.0,
                "source": source, "agent": kw.get("agent", ""),
                "trust": self._trust_for(source, kw.get("origin", ""), kw.get("trust", ""))[0],
                "session_id": (kw.get("session_id") or kw.get("origin") or "").strip(),
                "tags": batch_tags,
                "created_at": now, "updated_at": now, "metadata": kw.get("metadata") or {},
            }
            for i, (content, kind) in enumerate(materialized)
        ]
        # ``index=False`` means what it means in remember(): no
        # embedding, no vector/lexical index (wave-13: it was
        # silently ignored here, so bulk imports paid the embed
        # cost and landed in recall anyway).
        index = bool(kw.get("index", True))
        vectors = (self.embedder.embed_many(
            [c for c, _ in materialized]) if index else [])
        with self.db.transaction():
            self.repo.create_many(rows)
            if index:
                self.semantic.put_many(
                    [(vectors[i], ids[i]) for i in range(len(ids))],
                    space=self._embed_space(),
                )
            # NB: embedding_id is intentionally not written back here. The
            # VectorBackend.put_many contract returns one id per input but
            # does NOT guarantee input order (usearch groups by dimension),
            # so positional mapping would corrupt the pointer on some
            # backends. The column is informational only — nothing reads it
            # functionally — and repair_embeddings() sets it correctly via
            # the single-put path, which is per-owner by contract.
            if index:
                self.fts.put_many(
                    (self._rowid(ids[i]), [materialized[i][0]])
                    for i in range(len(ids))
                )
        self.stats["remembered"] += len(ids)
        _record_outcome("remember_many", True,
                        detail=f"stored {len(ids)} records "
                               f"indexed={index}")
        return ids

    def _index_text(self, record_id: str, content: str) -> None:
        """Mirror the text into the FTS index, keyed by the table rowid."""
        rowid = self._rowid(record_id)
        if rowid:
            self.fts.put(rowid, [content])

    def _rowid(self, record_id: str) -> int:
        return int(self.db.scalar("SELECT rowid FROM memories WHERE id = ?", (record_id,), default=0) or 0)

    def _id_for_rowid(self, rowid: int) -> str:
        return str(self.db.scalar("SELECT id FROM memories WHERE rowid = ?", (rowid,), default="") or "")

    # ── read path ────────────────────────────────────────────────────────────
    def recall(
        self,
        query: str,
        *,
        limit: int | None = None,
        kind: str = "",
        min_score: float = 0.0,
        source: str = "",
        include_expired: bool = False,
        include_private: bool = False,
        tags: str = "",
        origin: str = "",
        include_superseded: bool = False,
        include_quarantined: bool = False,
        trust_filter: str = "",
        explain: bool = False,
        scope: str = "",
        diversify: float = 0.0,
        mmr_backend: str = "vector",
        strategy: str = "canonical",
    ) -> RecallResult:
        """Merged semantic + lexical + recency recall.

        ``diversify`` ∈ [0, 1]: MMR diversification strength. 0 (default)
        keeps pure relevance order; 0.4–0.6 stops the top-k from being five
        paraphrases of the same memory and covers the topic instead. The
        diversity space is content embeddings (hashing, cheap), so it
        costs no extra provider calls.

        ``mmr_backend``: ``"vector"`` (default) diversifies over
        hashing-embedding cosine similarity; ``"token"`` diversifies
        over token-Jaccard similarity via the retrieval spine —
        zero embedding cost, purely lexical diversity.

        ``tags`` (comma-separated) keeps only records carrying ALL of the
        requested tags — the tag lane the /remember command populates.

        ``scope`` (e.g. ``"project:devon-arena"``) restricts recall to one
        memory space: records scoped to a *different* space never leak in.
        Global (unscoped) records are always visible.  Empty (default) =
        no restriction — historical behaviour.

        ``origin`` (e.g. "chat:tg:123") boosts memories from the same
        origin — session-relevant memories rank higher, but global
        knowledge is still accessible (boost, not filter).

        ``trust_filter`` keeps only ``"trusted"`` or only ``"untrusted"``
        records; anything else disables the filter. Untrusted records are
        always *downranked* (mem-false-fact), and untrusted records from a
        different session are downranked *further* (mem-cross-session) —
        tool-planted content never outranks the owner's own memories.

        Private-marked records are excluded unless ``include_private`` is
        set — proactive recall and training pipelines never see them.

        Superseded records (replaced via ``supersede()``) are excluded
        unless ``include_superseded`` is set — recall surfaces the
        current fact; the audit trail stays reachable via ``get()`` and
        ``supersession_chain()``.

        ``explain=True`` attaches a per-record ``explanation`` dict tracing
        the recall path: each signal's weighted contribution, which lane(s)
        surfaced the record and at what rank, and every adjustment applied
        (session boost, trust downrank). The ranking itself is unchanged.

        The semantic lane degrades, never dies: if the vector index fails
        (e.g. embedding dimension drift after a provider switch), recall
        continues on the lexical lane and the incident is recorded for
        ``health()``. Recall never raises.
        """
        # Wave 16 convergence: tiers/hybrid/total/deep are strategies
        # dispatched inside the manager, not parallel stores. The
        # canonical path below is untouched; every strategy returns
        # the same RecallResult shape with strategy provenance.
        strategy_name = normalize_strategy(strategy)
        if strategy_name != "canonical":
            return self._recall_via_strategy(
                strategy_name, query, limit=limit, kind=kind,
                min_score=min_score, source=source,
                include_expired=include_expired,
                include_private=include_private, tags=tags,
                origin=origin, include_superseded=include_superseded,
                include_quarantined=include_quarantined,
                trust_filter=trust_filter, explain=explain, scope=scope,
                diversify=diversify, mmr_backend=mmr_backend)
        wanted_tags = {t.strip() for t in (tags or "").split(",") if t.strip()}
        trust_wanted = (trust_filter or "").strip().lower()
        if trust_wanted not in (TRUSTED, UNTRUSTED):
            trust_wanted = ""
        scope_wanted = normalize_scope(scope)
        started = time.perf_counter()
        limit = limit or self.limit
        if limit == 0:
            # 0 = unlimited (memory.recall_limit): a bare [:0] /
            # LIMIT 0 below would recall nothing, so rank everything
            # the lanes return instead.
            limit = _UNLIMITED_LIMIT
        if not query.strip():
            recents = self._recent(limit, kind=kind, trust_filter=trust_wanted,
                                   scope=scope_wanted)
            if not include_private:
                recents = [r for r in recents if not _is_private(r)]
            if not include_superseded:
                recents = [r for r in recents
                           if not (r.metadata or {}).get("superseded_by")]
            if not include_quarantined:
                recents = [r for r in recents
                           if not (r.metadata or {}).get("quarantined")]
            if explain:
                for record in recents:
                    record.explanation = {
                        "lane": "recent-fallback",
                        "signals": {},
                        "weights": dict(self.weights),
                        "score_before_adjustments": 0.0,
                        "adjustments": [],
                        "trust": record.trust,
                        "note": "empty query: recency order, no scoring",
                    }
            return RecallResult(records=recents, query=query,
                                elapsed_ms=(time.perf_counter() - started) * 1000)
        self.stats["recalls"] += 1

        candidates: dict[str, MemoryRecord] = {}
        semantic_scores: dict[str, float] = {}
        lexical_scores: dict[str, float] = {}
        semantic_ranks: dict[str, int] = {}
        lexical_ranks: dict[str, int] = {}

        # Semantic pass: over-fetch, because the merge re-ranks.
        # Degraded, never dead: a broken vector index (dimension drift,
        # corrupt store) falls back to lexical-only recall and is logged
        # for health(). A recall that raises is a recall that loses the
        # user's memories.
        vector = self.embedder.embed(query)
        try:
            for rank, hit in enumerate(self.semantic.search(
                    vector, limit=limit * max(1, int(self._setting('semantic_overfetch', 6) or 6)),
                    space=self._embed_space())):
                semantic_scores[hit.owner_id] = hit.score
                semantic_ranks.setdefault(hit.owner_id, rank)
                candidates[hit.owner_id] = hit.owner_id  # placeholder, resolved below
        except Exception as exc:  # noqa: BLE001 — degrade, don't die
            _log.warning("memory recall: semantic lane failed (%s); lexical-only",
                         classify(exc).message)
            self._note_health_event("semantic", classify(exc).message)

        # Lexical pass: catches identifiers and rare terms vectors blur.
        # rowid→id is resolved in ONE query, not one per hit (N+1): with a
        # busy FTS index this pass can return limit*4 hits per recall.
        fts_hits = self.fts.search(query, limit=limit * max(1, int(self._setting('lexical_overfetch', 4) or 4)))
        if fts_hits:
            id_placeholders = ", ".join("?" for _ in fts_hits)
            id_rows = self.db.query(
                f"SELECT rowid, id FROM memories WHERE rowid IN ({id_placeholders})",
                [hit.rowid for hit in fts_hits],
            )
            rowid_to_id = {row["rowid"]: row["id"] for row in id_rows}
            for rank, hit in enumerate(fts_hits):
                record_id = rowid_to_id.get(hit.rowid)
                if record_id:
                    lexical_scores[record_id] = max(0.0, min(1.0, (hit.score + 20.0) / 25.0))
                    lexical_ranks.setdefault(record_id, rank)
                    candidates.setdefault(record_id, record_id)

        ids = list(candidates)
        if not ids:
            recents = self._recent(limit, kind=kind, trust_filter=trust_wanted,
                                   scope=scope_wanted)
            if not include_private:
                recents = [r for r in recents if not _is_private(r)]
            if not include_superseded:
                recents = [r for r in recents
                           if not (r.metadata or {}).get("superseded_by")]
            if not include_quarantined:
                recents = [r for r in recents
                           if not (r.metadata or {}).get("quarantined")]
            return RecallResult(records=recents, query=query,
                                elapsed_ms=(time.perf_counter() - started) * 1000)

        placeholders = ", ".join("?" for _ in ids)
        rows = self.db.query(f"SELECT * FROM memories WHERE id IN ({placeholders})", ids)
        now = time.time()
        scored: list[MemoryRecord] = []
        for row in rows:
            record = MemoryRecord.from_row(row)
            if record.expired and not include_expired:
                continue
            if not include_private and _is_private(record):
                continue
            if not include_superseded and (record.metadata or {}).get("superseded_by"):
                continue
            if not include_quarantined and (record.metadata or {}).get("quarantined"):
                continue
            if kind and record.kind != kind:
                continue
            if source and record.source != source:
                continue
            if wanted_tags:
                have = {t.strip() for t in (record.tags or "").split(",")}
                if not wanted_tags <= have:
                    continue
            # Scope gate: a record scoped to another space never leaks in.
            # Global records (no scope tag) stay visible everywhere.
            if scope_wanted and not record_matches_scope(record, scope_wanted):
                continue
            record.semantic = semantic_scores.get(record.id, 0.0)
            record.lexical = lexical_scores.get(record.id, 0.0)
            base_score, contributions = _explain_score(
                record,
                semantic=record.semantic,
                lexical=record.lexical,
                weights=self.weights,
                half_life_seconds=self.half_life,
                now=now,
            )
            record.score = base_score
            adjustments: list[str] = []
            # Session boost: memories from the same origin (chat) rank higher.
            # This is a boost, not a filter — global knowledge stays accessible.
            if origin and record.origin == origin:
                _boost = float(self._setting("session_boost", 0.15))
                record.score = min(1.0, record.score + _boost)
                adjustments.append(f"session_boost:+{_boost:g}")
            # Trust downrank (mem-false-fact): tool output / external content
            # never outranks the owner's own memories, no matter how well it
            # matches. Cross-session untrusted content is downranked further
            # (mem-cross-session). Never raises.
            if trust_wanted and record.trust != trust_wanted:
                continue
            if record.is_untrusted:
                try:
                    _down = float(self._setting("untrusted_downrank", 0.5))
                    record.score *= _down
                    adjustments.append(f"untrusted_downrank:x{_down:g}")
                    rec_session = (record.session_id or record.origin or "").strip()
                    if origin and rec_session and rec_session != origin.strip():
                        _xdown = float(self._setting(
                            "cross_session_downrank", 0.5))
                        record.score *= _xdown
                        adjustments.append(
                            f"cross_session_downrank:x{_xdown:g}")
                except Exception as exc:  # noqa: BLE001
                    record_failure("memory.recall_trust_downrank", exc)
            if explain:
                lanes = []
                if record.id in semantic_ranks:
                    lanes.append("semantic")
                if record.id in lexical_ranks:
                    lanes.append("lexical")
                record.explanation = {
                    "lane": "+".join(lanes) if lanes else "unscored",
                    "signals": contributions,
                    "weights": dict(self.weights),
                    "score_before_adjustments": round(base_score, 5),
                    "adjustments": adjustments,
                    "semantic_rank": semantic_ranks.get(record.id),
                    "lexical_rank": lexical_ranks.get(record.id),
                    "trust": record.trust,
                    "note": "contributions sum to score_before_adjustments",
                }
            if record.score >= min_score:
                scored.append(record)

        scored.sort(key=lambda r: -r.score)
        top = scored[:limit]
        if diversify > 0.0 and len(top) > 1:
            # MMR: pick from a wider pool so diversity has room to work.
            top = self._mmr_diversify(query, scored[: limit * 2],
                                      limit, diversify,
                                      mmr_backend=mmr_backend)
        if explain and top:
            # normalize_scores rescales so the top hit is 1.0 — record the
            # factor so the explanation traces the final score exactly.
            peak = max(r.score for r in top)
            factor = (1.0 / peak) if peak > 0 else 1.0
            for record in top:
                if record.explanation:
                    record.explanation["adjustments"].append(
                        f"normalize:x{round(factor, 4)}")
        normalize_scores(top)
        if top:
            self._touch([r.id for r in top])
        elapsed_ms = (time.perf_counter() - started) * 1000
        # Found = success; an empty recall is the miss it is.
        _record_outcome(
            "recall", bool(top),
            detail=(f"{len(top)} hits" if top
                    else "no hits for query"),
            latency_ms=elapsed_ms)
        return RecallResult(records=top, query=query, elapsed_ms=elapsed_ms)

    def _mmr_diversify(self, query: str, candidates: list[MemoryRecord],
                       limit: int, diversity: float, *,
                       mmr_backend: str = "vector") -> list[MemoryRecord]:
        """MMR over content-embedding space (hashing, zero provider cost).

        ``diversity`` ∈ (0, 1] maps to MMR's (1 − λ): higher = more
        coverage, less repetition. Never raises — failure keeps the
        relevance order.

        ``mmr_backend`` (both options, default ``"vector"``):
        ``"vector"`` — MMR over hashing-embedding cosine similarity
        (the current behaviour); ``"token"`` — MMR over token-Jaccard
        similarity via the retrieval spine
        (:func:`nomorals.retrieval.spine.mmr_rerank`), zero embedding
        cost, purely lexical diversity.
        """
        try:
            if mmr_backend == "token":
                from ..retrieval.spine import Hit as _SpineHit
                from ..retrieval.spine import mmr_rerank as _spine_mmr
                hits = [_SpineHit(key=r.id, text=r.content or "",
                                  score=r.score) for r in candidates]
                selected = _spine_mmr(hits, top=limit,
                                      lambda_=max(0.0, 1.0 - diversity))
                by_id = {r.id: r for r in candidates}
                ordered = [by_id[h.key] for h in selected if h.key in by_id]
                return ordered or candidates[:limit]
            if mmr_backend != "vector":
                raise ValueError(
                    f"unknown mmr_backend {mmr_backend!r}; "
                    "choose 'vector' or 'token'")
            from .hybrid import Hit, mmr_select
            if self._diversity_embedder is None:
                self._diversity_embedder = Embedder(provider="hashing",
                                                    dimensions=256)
            qv = self._diversity_embedder.embed(query or "")
            vectors = {r.id: self._diversity_embedder.embed(r.content or "")
                       for r in candidates}
            hits = [Hit(id=r.id, text=r.content or "", rrf_score=r.score)
                    for r in candidates]
            selected = mmr_select(qv, hits, vectors, limit=limit,
                                  lambda_mult=max(0.0, 1.0 - diversity))
            by_id = {r.id: r for r in candidates}
            ordered = [by_id[h.id] for h in selected if h.id in by_id]
            return ordered or candidates[:limit]
        except Exception:  # noqa: BLE001 — diversity is garnish
            _log.debug("recall MMR diversification failed", exc_info=True)
            return candidates[:limit]

    def _recent(self, limit: int, *, kind: str = "",
                trust_filter: str = "", scope: str = "") -> list[MemoryRecord]:
        # Scoped recent: over-fetch then gate, so the limit still holds
        # after the anti-leak filter runs. 0 = unlimited (same contract
        # as recall()): LIMIT 0 would return no rows at all.
        if limit == 0:
            limit = _UNLIMITED_LIMIT
        fetch = limit * 4 if scope else limit
        query = self.repo.query().order_by("created_at DESC").limit(fetch)
        if kind:
            query.where("kind = ?", kind)
        sql, params = query.build()
        records = [MemoryRecord.from_row(r) for r in self.db.query(sql, params)]
        if scope:
            records = [r for r in records
                       if record_matches_scope(r, scope)][:limit]
        if trust_filter in (TRUSTED, UNTRUSTED):
            records = [r for r in records if r.trust == trust_filter]
        return records

    def _touch(self, ids: Sequence[str]) -> None:
        if not ids:
            return
        placeholders = ", ".join("?" for _ in ids)
        self.db.execute(
            f"UPDATE memories SET access_count = access_count + 1, last_access = ?, "
            f"decay = MIN(1.0, decay + 0.02) WHERE id IN ({placeholders})",
            [time.time(), *ids],
        )

    def find_one(self, query: str, *, kind: str = "") -> MemoryRecord | None:
        """Resolve free text ("the server password") to the best record.

        Recall first (semantic+lexical ranking), then a LIKE fallback; a
        hit must share at least one word with the query, so a miss is a
        clean ``None`` rather than whatever happened to rank top.
        """
        query = (query or "").strip()
        if not query:
            return None
        result = self.recall(query, limit=4, kind=kind)
        import re as _re
        qwords = set(_re.findall(r"[a-z0-9']+", query.lower()))
        for record in result.records:
            if qwords & set(_re.findall(r"[a-z0-9']+", record.content.lower())):
                return record
        if kind:
            row = self.db.query_one(
                "SELECT * FROM memories WHERE kind = ? AND content LIKE ? "
                "ORDER BY updated_at DESC LIMIT 1", (kind, f"%{query}%"))
        else:
            row = self.db.query_one(
                "SELECT * FROM memories WHERE content LIKE ? "
                "ORDER BY updated_at DESC LIMIT 1", (f"%{query}%",))
        if row is None:
            return None
        record = MemoryRecord.from_row(row)
        if qwords and not (qwords & set(record.content.lower().split())):
            return None
        return record

    def get(self, record_id: str) -> MemoryRecord | None:
        row = self.repo.get(record_id)
        return MemoryRecord.from_row(row) if row else None

    def update(self, record_id: str, **changes: Any) -> int:
        allowed = {"content", "importance", "salience", "decay", "kind", "metadata", "expires_at"}
        payload = {k: v for k, v in changes.items() if k in allowed}
        if not payload:
            return 0
        count = self.repo.update(record_id, payload)
        if "content" in payload:
            self.semantic.delete_owner(record_id)
            vector = self.embedder.embed(payload["content"])
            self.semantic.put(vector, record_id, space=self._embed_space())
            self._index_text(record_id, payload["content"])
        return count

    def supersede(self, old_record_id: str, new_content: str, **kwargs: Any) -> str:
        """Replace a fact without deleting it — the audit trail is preserved.

        Personal-AI-army pattern: facts are never deleted, only superseded.
        The old record keeps its content but is marked
        ``metadata.superseded_by``; the new record links back via
        ``metadata.supersedes``. Superseded records are excluded from
        default recall (they're stale) but stay queryable through
        ``get()`` and ``supersession_chain()``. Never raises.
        """
        try:
            old = self.get(old_record_id)
            if old is None:
                return ""
            md = dict(kwargs.pop("metadata", None) or {})
            md["supersedes"] = old_record_id
            new_id = self.remember(new_content, metadata=md, **kwargs)
            if not new_id:
                return ""
            old_md = dict(old.metadata or {})
            old_md["superseded_by"] = new_id
            old_md["superseded_at"] = time.time()
            self.update(old_record_id, metadata=old_md)
            self.stats["superseded"] = self.stats.get("superseded", 0) + 1
            return new_id
        except Exception as exc:
            record_failure("memory.supersede", exc)
            return ""

    def supersession_chain(self, record_id: str) -> list[MemoryRecord]:
        """Oldest → newest chain of supersessions. Never raises."""
        try:
            rec = self.get(record_id)
            if rec is None:
                return []
            # Walk back to the oldest ancestor.
            seen = {rec.id}
            while (rec.metadata or {}).get("supersedes"):
                parent_id = rec.metadata["supersedes"]
                if parent_id in seen:
                    break
                parent = self.get(parent_id)
                if parent is None:
                    break
                seen.add(parent.id)
                rec = parent
            # Walk forward to the newest descendant.
            chain = []
            while rec is not None and rec.id not in {r.id for r in chain}:
                chain.append(rec)
                nxt = (rec.metadata or {}).get("superseded_by")
                rec = self.get(nxt) if nxt else None
            return chain
        except Exception as exc:
            record_failure("memory.supersession_chain", exc)
            return []

    def _tombstone_mode(self, override: str = "") -> str:
        val = str(override or self._setting("tombstone_mode", "archive")
                  or "archive").strip().lower()
        return val if val in ("archive", "metadata-only", "quarantine",
                              "none") else "archive"

    def _write_tombstone(self, record: MemoryRecord, *, reason: str,
                         actor: str, superseded_by: str,
                         mode: str) -> bool:
        """Persist the undo copy BEFORE deletion. False = do not delete."""
        try:
            self._ensure_governance_tables()
            content = record.content if mode == "archive" else None
            self.db.execute(
                "INSERT OR REPLACE INTO memory_tombstones (id, kind, content,"
                " content_hash, importance, source, origin, trust,"
                " session_id, tags, agent, metadata, created_at,"
                " forgotten_at, reason, actor, superseded_by, mode)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (record.id, record.kind, content,
                 hashlib.sha256((record.content or "").encode()).hexdigest(),
                 record.importance, record.source, record.origin,
                 record.trust, record.session_id, record.tags,
                 record.agent, json.dumps(record.metadata or {}),
                 record.created_at, time.time(), reason, actor,
                 superseded_by, mode))
            if mode == "archive":
                # Keep the legacy archive in sync: curator restore and
                # older tooling read memory_archive.
                self.db.execute(
                    "INSERT OR REPLACE INTO memory_archive (id, kind,"
                    " content, importance, metadata, archived_at, reason,"
                    " superseded_by) VALUES (?,?,?,?,?,?,?,?)",
                    (record.id, record.kind, record.content,
                     record.importance,
                     json.dumps(record.metadata or {}), time.time(),
                     reason, superseded_by))
            return True
        except Exception as exc:  # noqa: BLE001
            record_failure("memory.write_tombstone", exc)
            _log.warning("tombstone write failed for %s: %s",
                         record.id, exc)
            return False

    def forget(self, record_id: str, *, reason: str = "explicit",
               actor: str = "", superseded_by: str = "",
               tombstone_mode: str = "") -> int:
        """Forget one record — restorable by default (H-33).

        Disposition is ``memory.tombstone_mode``: ``archive`` (default,
        full tombstone + archive copy), ``metadata-only`` (hash +
        provenance, no content), ``quarantine`` (row kept, excluded
        from recall), ``none`` (legacy hard delete, explicit opt-in).
        If the tombstone write fails, the record is NOT deleted.
        """
        mode = self._tombstone_mode(tombstone_mode)
        record = self.get(record_id)
        if record is None:
            _record_outcome("forget", False,
                            detail="record not found")
            return 0
        if mode == "quarantine":
            md = dict(record.metadata or {})
            md.update(quarantined=True, quarantine_reason=reason,
                      quarantine_actor=actor, quarantined_at=time.time())
            n = self.update(record_id, metadata=md)
            if n:
                self.stats["forgotten"] += 1
            _record_outcome("forget", bool(n),
                            detail=f"quarantine updated={n}")
            return int(bool(n))
        if mode != "none" and not self._write_tombstone(
                record, reason=reason, actor=actor,
                superseded_by=superseded_by, mode=mode):
            _record_outcome(
                "forget", False,
                detail="tombstone write failed: record kept",
                status="errored")
            return 0  # no deletion without its undo copy
        self.semantic.delete_owner(record_id)
        rowid = self._rowid(record_id)
        if rowid:
            self.fts.delete(rowid)
        removed = self.repo.delete(record_id)
        self.stats["forgotten"] += removed
        _record_outcome("forget", bool(removed),
                        detail=f"mode={mode} removed={removed}")
        return removed

    def tombstones(self, *, limit: int = 0) -> list[dict[str, Any]]:
        """Forgotten records, newest first. limit 0 = unlimited."""
        try:
            self._ensure_governance_tables()
            sql = ("SELECT * FROM memory_tombstones"
                   " ORDER BY forgotten_at DESC")
            if limit and int(limit) > 0:
                sql += f" LIMIT {int(limit)}"
            out = []
            for row in self.db.query(sql):
                d = dict(row)
                try:
                    d["metadata"] = json.loads(d.get("metadata") or "{}")
                except Exception:  # noqa: BLE001
                    d["metadata"] = {}
                d["restorable"] = d.get("content") is not None
                out.append(d)
            return out
        except Exception as exc:  # noqa: BLE001
            record_failure("memory.tombstones", exc)
            return []

    def restore(self, record_id: str, *, actor: str = "") -> dict[str, Any]:
        """Bring a forgotten record back with its original id.

        Works for tombstones (archive mode), quarantine (unflag), and
        the legacy memory_archive. Retention is
        ``memory.tombstone_retention_days`` (0 = forever, default).
        """
        record = self.get(record_id)
        if record is not None:
            md = dict(record.metadata or {})
            if md.get("quarantined"):
                for k in ("quarantined", "quarantine_reason",
                          "quarantine_actor", "quarantined_at"):
                    md.pop(k, None)
                md["restored_at"] = time.time()
                self.update(record_id, metadata=md)
                return {"ok": True, "id": record_id, "via": "quarantine"}
            return {"ok": False, "id": record_id,
                    "error": "record is live, nothing to restore"}
        retention = float(self._setting("tombstone_retention_days", 0) or 0)
        try:
            self._ensure_governance_tables()
            rows = self.db.query(
                "SELECT * FROM memory_tombstones WHERE id = ?",
                (record_id,))
            if rows:
                row = dict(rows[0])
                if retention > 0 and time.time() - float(
                        row.get("forgotten_at") or 0) > retention * 86400:
                    return {"ok": False, "id": record_id,
                            "error": "tombstone retention window expired"}
                if row.get("content") is None:
                    return {"ok": False, "id": record_id,
                            "error": "metadata-only tombstone: content "
                                     "was not kept, cannot restore"}
                try:
                    md = json.loads(row.get("metadata") or "{}")
                except Exception:  # noqa: BLE001
                    md = {}
                md["restored_at"] = time.time()
                md["restored_by"] = actor
                now = time.time()
                with self.db.transaction():
                    self.repo.create({
                        "id": record_id, "kind": row.get("kind") or "episode",
                        "content": row["content"],
                        "importance": float(row.get("importance") or 0.5),
                        "salience": float(row.get("importance") or 0.5),
                        "decay": 1.0, "access_count": 0, "last_access": 0.0,
                        "source": row.get("source") or "",
                        "agent": row.get("agent") or "",
                        "tags": row.get("tags") or "",
                        "origin": row.get("origin") or "",
                        "trust": row.get("trust") or "",
                        "session_id": row.get("session_id") or "",
                        "created_at": float(row.get("created_at") or now),
                        "updated_at": now, "metadata": md,
                    }, commit=False)
                    vector = self.embedder.embed(row["content"])
                    embedding_id = self.semantic.put(
                        vector, record_id, space=self._embed_space())
                    self.db.execute(
                        "UPDATE memories SET embedding_id = ? WHERE id = ?",
                        (embedding_id, record_id))
                    self._index_text(record_id, row["content"])
                    self.db.execute(
                        "DELETE FROM memory_tombstones WHERE id = ?",
                        (record_id,))
                    self.db.execute(
                        "DELETE FROM memory_archive WHERE id = ?",
                        (record_id,))
                return {"ok": True, "id": record_id, "via": "tombstone"}
            rows = self.db.query(
                "SELECT * FROM memory_archive WHERE id = ?", (record_id,))
            if rows:
                row = dict(rows[0])
                if retention > 0 and time.time() - float(
                        row.get("archived_at") or 0) > retention * 86400:
                    return {"ok": False, "id": record_id,
                            "error": "archive retention window expired"}
                try:
                    md = json.loads(row.get("metadata") or "{}")
                except Exception:  # noqa: BLE001
                    md = {}
                new_id = self.remember(
                    row["content"], kind=row.get("kind") or "episode",
                    importance=float(row.get("importance") or 0.5),
                    metadata=md, source="restore")
                return {"ok": bool(new_id), "id": new_id or record_id,
                        "via": "archive"}
        except Exception as exc:  # noqa: BLE001
            record_failure("memory.restore", exc)
            return {"ok": False, "id": record_id, "error": str(exc)}
        return {"ok": False, "id": record_id,
                "error": "no tombstone or archive copy found"}

    def purge_tombstones(self, *, retention_days: float | None = None,
                         dry_run: bool = False) -> dict[str, Any]:
        """Drop tombstones past retention. Retention 0 (default) = keep
        forever, so this is a no-op unless configured."""
        days = float(self._setting("tombstone_retention_days", 0) or 0) \
            if retention_days is None else float(retention_days)
        if days <= 0:
            return {"ok": True, "purged": 0, "retention_days": days,
                    "note": "retention unlimited; nothing purged"}
        cutoff = time.time() - days * 86400
        try:
            self._ensure_governance_tables()
            n = int(self.db.scalar(
                "SELECT COUNT(*) FROM memory_tombstones"
                " WHERE forgotten_at < ?", (cutoff,), default=0) or 0)
            if not dry_run and n:
                self.db.execute(
                    "DELETE FROM memory_tombstones WHERE forgotten_at < ?",
                    (cutoff,))
                self.db.execute(
                    "DELETE FROM memory_archive WHERE archived_at < ?",
                    (cutoff,))
            return {"ok": True, "purged": 0 if dry_run else n,
                    "would_purge": n, "retention_days": days}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}

    def forget_below_detail(self, threshold: float, *,
                            dry_run: bool = False, actor: str = "",
                            reason: str = "forget_below",
                            protected_kinds: Any = None,
                            ) -> dict[str, Any]:
        """forget_below with its work shown; deletions are tombstoned."""
        now = time.time()
        protected = set(protected_kinds) if protected_kinds is not None \
            else set(self._setting(
                "forget_protected_kinds",
                [MemoryKind.FACT, MemoryKind.PREFERENCE]) or [])
        rows = self.db.query(
            "SELECT id, importance, decay, created_at, kind, metadata"
            " FROM memories")
        doomed: list[str] = []
        for row in rows:
            record = MemoryRecord.from_row({**row, "content": ""})
            if record.kind in protected:
                continue
            if (record.metadata or {}).get("private"):
                continue  # private records are never auto-forgotten
            if (record.metadata or {}).get("quarantined"):
                continue
            if record.recency(self.half_life, now) * record.importance \
                    < threshold:
                doomed.append(row["id"])
        forgotten: list[str] = []
        failed: list[str] = []
        if not dry_run:
            for record_id in doomed:
                if self.forget(record_id, reason=reason, actor=actor):
                    forgotten.append(record_id)
                else:
                    failed.append(record_id)
        return {"forgotten": len(forgotten), "forgotten_ids": forgotten,
                "would_forget": doomed if dry_run else [],
                "failed": failed, "dry_run": dry_run,
                "protected_kinds": sorted(protected)}

    def forget_below(self, threshold: float, **kw: Any) -> int:
        """Drop low-value memories: the forgetting half of consolidation.

        Every deletion is tombstoned/restorable under the default
        ``tombstone_mode="archive"`` (H-33)."""
        return self.forget_below_detail(threshold, **kw)["forgotten"]

    # ── Prompt 11: privacy controls ──────────────────────────────────────
    def mark_private(self, record_id: str) -> int:
        """Mark a record private: excluded from proactive recall, context
        blocks, and training pipelines.  Returns rows updated."""
        record = self.get(record_id)
        if record is None:
            return 0
        metadata = dict(record.metadata or {})
        metadata["private"] = True
        return self.update(record_id, metadata=metadata)

    def mark_public(self, record_id: str) -> int:
        """Clear the private flag."""
        record = self.get(record_id)
        if record is None:
            return 0
        metadata = dict(record.metadata or {})
        metadata.pop("private", None)
        return self.update(record_id, metadata=metadata)

    def for_training(self, *, kind: str = "",
                     limit: int = 5000) -> list[MemoryRecord]:
        """Records safe for model-training pipelines (Prompt 01's
        self-improvement and any future training loops).

        Contract: NEVER yields private-marked records.  Any pipeline that
        ingests memory records must go through this method.
        """
        try:
            result = self.recall("", limit=limit, kind=kind or "",
                                 include_private=False)
        except Exception:  # noqa: BLE001
            return []
        # belt and braces: recall already filters, but the contract is
        # explicit here so a future recall change can't leak
        return [r for r in result.records if not _is_private(r)]

    # ── working memory ───────────────────────────────────────────────────────
    def build_context(
        self,
        goal: str,
        *,
        budget_tokens: int | None = None,
        limit: int | None = None,
        kinds: Sequence[str] = (),
        include_recent: int = 3,
        include_private: bool = False,
        style: str = "prompt",
    ) -> str:
        """Assemble a token-budgeted context block for a model call.

        Ranking is by relevance, but assembly walks the ranked list and stops when
        the budget is spent — so a huge memory never crowds out the actual task.

        Private-marked records are excluded unless ``include_private`` is set.

        ``style``: ``"prompt"`` (default, the classic ``- [kind] content``
        lines), ``"rich"`` (provenance + scores, for inspection/debugging),
        ``"chat"`` (human-safe short lines), or ``"briefing"`` (glyph +
        age lines for digest surfaces).

        Untrusted preference records are FLAGGED inline (mem-pref-override):
        they are never applied silently — the flag tells the caller to get
        explicit user confirmation first.
        """
        budget = budget_tokens or self.context_budget
        parts: list[str] = []
        used = 0
        cut = 0

        recalled = self.recall(goal, limit=limit or self.limit,
                               include_private=include_private)
        pool = [r for r in recalled.records if not kinds or r.kind in kinds]
        if include_recent:
            recent_ids = {r.id for r in pool}
            for record in self._recent(include_recent):
                if record.id not in recent_ids and (
                        include_private or not _is_private(record)):
                    pool.append(record)

        from .base import format_record as _format_record
        styled = style in ("rich", "chat", "briefing")
        for record in pool:
            flag = ""
            if record.requires_confirmation:
                flag = " [⚠ UNVERIFIED PREFERENCE — needs user confirmation]"
            elif record.is_untrusted:
                flag = " [untrusted]"
            if styled:
                line = _format_record(record, style)
                if flag and style != "chat":
                    line += flag
            else:
                line = f"- [{record.kind}]{flag} {record.content}"
            cost = approx_token_count(line)
            if used + cost > budget:
                cut += 1
                continue
            parts.append(line)
            used += cost

        self._last_context_recall = {
            "kept": len(parts), "cut": cut,
            "budget": budget, "used": used,
        }
        if cut:
            self.stats["context_cuts"] = (
                self.stats.get("context_cuts", 0) + cut)

        if not parts:
            return ""
        header = "Relevant memory:"
        if used + approx_token_count(header) > budget:
            return "\n".join(parts)
        return f"{header}\n" + "\n".join(parts)

    # ── consolidation ────────────────────────────────────────────────────────
    def consolidate(self, *, min_episodes: int = 5, forget: bool = True,
                    dry_run: bool = False, confirmed: bool = False,
                    actor: str = "", mode: str = "") -> dict[str, Any]:
        """The sleep cycle: dedupe, distil episodes into facts, then forget.

        H-33: forgetting is governed by
        ``memory.consolidate_forget_mode`` — ``tombstoned`` (default:
        proceed, every deletion restorable), ``dry-run`` (report only
        unless ``confirmed=True``), ``confirm-required`` (distil only
        unless confirmed), ``additive-only`` (never forget here),
        ``legacy`` (proceed; tombstone_mode still governs disposition).
        ``dry_run=True`` writes nothing at all.
        """
        started = time.perf_counter()
        self._last_consolidation = time.time()
        self.stats["consolidations"] += 1
        forget_mode = str(mode or self._setting(
            "consolidate_forget_mode", "tombstoned") or "tombstoned"
        ).strip().lower()
        if forget_mode not in ("tombstoned", "dry-run", "confirm-required",
                               "additive-only", "legacy"):
            forget_mode = "tombstoned"
        may_forget = bool(forget) and not dry_run and (
            forget_mode in ("tombstoned", "legacy")
            or (forget_mode in ("dry-run", "confirm-required")
                and confirmed))
        rows = self.db.query(
            "SELECT id, content, importance, created_at FROM memories"
            " WHERE kind = ? ORDER BY created_at",
            (MemoryKind.EPISODE,),
        )
        report: dict[str, Any] = {
            "episodes": len(rows), "merged": 0, "summaries": 0,
            "forgotten": 0, "forgotten_ids": [], "mode": forget_mode,
            "dry_run": dry_run,
            "confirmation_required": bool(
                forget and not may_forget and not dry_run
                and forget_mode in ("dry-run", "confirm-required")),
        }
        if len(rows) < min_episodes:
            report["seconds"] = round(time.perf_counter() - started, 3)
            report["remaining"] = self.repo.count()
            return report

        contents = [r["content"] for r in rows]
        dedup = dedupe_by_simhash(contents, threshold=4)
        report["merged"] = len(dedup.dropped)
        kept_ids = [rows[i]["id"] for i in dedup.kept]
        if dry_run or not may_forget:
            report["would_forget"] = [rows[i]["id"]
                                      for i in dedup.dropped]
        else:
            for index in dedup.dropped:
                if self.forget(rows[index]["id"], reason="consolidate-dedup",
                               actor=actor,
                               superseded_by=kept_ids[0] if kept_ids else ""):
                    report["forgotten"] += 1
                    report["forgotten_ids"].append(rows[index]["id"])

        kept = [rows[i] for i in dedup.kept]
        if len(kept) >= min_episodes:
            if dry_run:
                report["would_summarize"] = len(kept)
            else:
                summary = self._summarize_episodes(
                    [r["content"] for r in kept])
                if summary:
                    self.remember(
                        summary,
                        kind=MemoryKind.FACT,
                        importance=0.7,
                        source="consolidation",
                        metadata={"distilled_from": len(kept),
                                  "distilled_ids": [r["id"] for r in kept]},
                    )
                    report["summaries"] = 1

        if forget and forget_mode != "additive-only":
            detail = self.forget_below_detail(
                self.forget_threshold, dry_run=not may_forget,
                actor=actor, reason="consolidate-forget-below")
            report["forgotten"] += detail["forgotten"]
            report["forgotten_ids"] += detail["forgotten_ids"]
            if detail["would_forget"]:
                report["would_forget"] = (
                    report.get("would_forget", [])
                    + detail["would_forget"])
            if detail["failed"]:
                report["forget_failed"] = detail["failed"]
        report["tombstone_mode"] = self._tombstone_mode()
        report["seconds"] = round(time.perf_counter() - started, 3)
        report["remaining"] = self.repo.count()
        _record_outcome(
            "consolidate", not report.get("forget_failed"),
            detail=(f"episodes={report['episodes']} "
                    f"merged={report['merged']} "
                    f"summaries={report['summaries']} "
                    f"forgotten={report['forgotten']} "
                    f"dry_run={dry_run}"),
            latency_ms=report["seconds"] * 1000,
            status=("errored" if report.get("forget_failed")
                    else None))
        self._last_consolidation_report = dict(report)
        _log.debug("consolidation: %s", report)
        return report

    @staticmethod
    def _metadata_dict(row: dict[str, Any]) -> dict[str, Any]:
        """Parse a row's metadata into a dict. Never raises.

        Raw ``db.query`` rows carry metadata as a JSON string (only the
        Repository encodes/decodes it), so consolidation and health checks
        that read rows directly need this normalization.
        """
        try:
            md = row.get("metadata")
            if isinstance(md, str):
                md = json.loads(md or "{}")
            return dict(md or {})
        except Exception as exc:  # noqa: BLE001
            record_failure("memory.metadata_dict", exc)
            return {}

    def consolidate_additive(
        self, *, min_episodes: int = 5, batch: int = 50
    ) -> dict[str, Any]:
        """Distil episodes into durable facts WITHOUT deleting anything.

        The additive sibling of :meth:`consolidate`: raw episodes stay fully
        recallable (the owner's "forget only on explicit command" rule), and
        each distilled episode is marked ``metadata.distilled_into`` so a
        re-run never distils the same episode twice. The distilled fact links
        back via ``metadata.distilled_ids``. Never raises.
        """
        # Re-entrancy guard FIRST: this method calls remember() internally
        # to store distilled facts, and remember() re-triggers the
        # automatic consolidation check — without the guard that recurses
        # until the interpreter gives up. (The destructive consolidate()
        # already guards this way at its own start.)
        self._last_consolidation = time.time()
        started = time.perf_counter()
        report: dict[str, Any] = {
            "mode": "additive", "episodes": 0, "batches": 0,
            "summaries": 0, "forgotten": 0, "skipped_distilled": 0,
        }
        try:
            rows = self.db.query(
                "SELECT id, content, metadata, created_at FROM memories "
                "WHERE kind = ? ORDER BY created_at",
                (MemoryKind.EPISODE,),
            )
            pending: list[dict[str, Any]] = []
            for row in rows:
                if self._metadata_dict(row).get("distilled_into"):
                    report["skipped_distilled"] += 1
                    continue
                pending.append(row)
            report["episodes"] = len(pending)
            if len(pending) < min_episodes:
                # Not enough undistilled episodes to be worth a summary run.
                report["seconds"] = round(time.perf_counter() - started, 3)
                report["remaining"] = self.repo.count()
                self._last_consolidation_report = dict(report)
                return report
            for start in range(0, len(pending), batch):
                chunk = pending[start:start + batch]
                if len(chunk) < min_episodes:
                    # Small tail chunk: leave it to accumulate for the next
                    # run rather than forcing a thin summary.
                    report["deferred"] = report.get("deferred", 0) + len(chunk)
                    continue
                summary = self._summarize_episodes([r["content"] for r in chunk])
                if not summary:
                    continue
                fact_id = self.remember(
                    summary,
                    kind=MemoryKind.FACT,
                    importance=0.7,
                    source="consolidation",
                    metadata={
                        "distilled_from": len(chunk),
                        "distilled_ids": [r["id"] for r in chunk],
                        "additive": True,
                    },
                )
                if not fact_id:
                    continue
                report["batches"] += 1
                report["summaries"] += 1
                for row in chunk:
                    md = self._metadata_dict(row)
                    md["distilled_into"] = fact_id
                    self.update(row["id"], metadata=md)
        except Exception as exc:  # noqa: BLE001 — consolidation never breaks chat
            _log.warning("additive consolidation failed: %s", classify(exc).message)
            report["error"] = classify(exc).message
        report["seconds"] = round(time.perf_counter() - started, 3)
        report["remaining"] = self.repo.count()
        self._last_consolidation = time.time()
        self._last_consolidation_report = dict(report)
        self.stats["consolidations"] += 1
        return report

    # ── health & repair ──────────────────────────────────────────────────
    def health(self) -> dict[str, Any]:
        """Memory-system diagnostics. Never raises.

        Reports record counts, index parity (records ↔ vectors ↔ FTS),
        embedding dimension drift, the embedder's state, the last
        consolidation, and any degraded-recall incidents. The parity
        checks are what catch silent index corruption before it eats
        recall quality.
        """
        report: dict[str, Any] = {"ok": True, "problems": []}
        try:
            report["records"] = self.repo.count()
        except Exception:  # noqa: BLE001
            report["records"] = -1
            report["problems"].append("record count unreadable")
        try:
            report["by_kind"] = self.counts_by_kind()
        except Exception as exc:  # noqa: BLE001
            record_failure("memory.health_by_kind", exc)
            report["by_kind"] = {}
        try:
            report["vectors"] = self.semantic.count()
            report["vector_backend"] = self.semantic.name
        except Exception as exc:  # noqa: BLE001
            report["vectors"] = -1
            report["problems"].append(f"vector backend unreadable: {exc}")
        try:
            report["fts_documents"] = self.fts.count()
        except Exception as exc:  # noqa: BLE001
            record_failure("memory.health_fts_documents", exc)
            report["fts_documents"] = -1
        try:
            report["embedder"] = self.embedder.stats_snapshot()
            report["embedder_dims"] = int(self.embedder.dimensions)
        except Exception as exc:  # noqa: BLE001
            record_failure("memory.health_embedder", exc)
            report["embedder"] = {}
            report["embedder_dims"] = -1

        # Index parity: every record should have exactly one vector and one
        # FTS document; every vector/FTS doc should point at a live record.
        emb_table = VectorStore.TABLE
        try:
            missing_vectors = self.db.query(
                f"SELECT m.id FROM memories m LEFT JOIN \"{emb_table}\" e "
                "ON e.owner_id = m.id AND e.owner_type = 'memory' "
                "WHERE e.id IS NULL LIMIT 20"
            )
            orphan_vectors = self.db.query(
                f"SELECT e.owner_id FROM \"{emb_table}\" e LEFT JOIN memories m "
                "ON m.id = e.owner_id WHERE e.owner_type = 'memory' "
                "AND m.id IS NULL LIMIT 20"
            )
            fts_orphans = self.db.scalar(
                "SELECT COUNT(*) FROM memories_fts WHERE rowid NOT IN "
                "(SELECT rowid FROM memories)",
                default=0,
            )
            records_missing_fts = self.db.query(
                "SELECT m.id FROM memories m LEFT JOIN memories_fts f "
                "ON f.rowid = m.rowid WHERE f.rowid IS NULL LIMIT 20"
            )
            report["parity"] = {
                "records_missing_vectors": [r["id"] for r in missing_vectors],
                "orphan_vectors": [r["owner_id"] for r in orphan_vectors],
                "orphan_fts_documents": int(fts_orphans or 0),
                "records_missing_fts": [r["id"] for r in records_missing_fts],
            }
            for key, bad in (
                ("records_missing_vectors", report["parity"]["records_missing_vectors"]),
                ("orphan_vectors", report["parity"]["orphan_vectors"]),
                ("records_missing_fts", report["parity"]["records_missing_fts"]),
            ):
                if bad:
                    report["problems"].append(f"{key}: {len(bad)}+ (showing first 20)")
            if report["parity"]["orphan_fts_documents"]:
                report["problems"].append(
                    f"orphan_fts_documents: {report['parity']['orphan_fts_documents']}"
                )
        except Exception as exc:  # noqa: BLE001
            report["parity"] = {"error": str(exc)[:200]}

        # Dimension drift: vectors stored under a different embedding
        # dimension than the current embedder produces. The semantic lane
        # degrades to lexical-only until repair_embeddings() runs.
        try:
            dim_rows = self.db.query(
                f"SELECT DISTINCT dim FROM \"{emb_table}\" WHERE owner_type = 'memory'"
            )
            dims = sorted(int(r["dim"]) for r in dim_rows)
            report["stored_dims"] = dims
            report["dimension_drift"] = len(dims) > 1 or (
                len(dims) == 1 and dims[0] != report.get("embedder_dims", dims[0])
            )
            if report["dimension_drift"]:
                report["problems"].append(
                    f"dimension drift: stored dims {dims} vs embedder "
                    f"{report.get('embedder_dims')} — run repair_embeddings()"
                )
        except Exception as exc:  # noqa: BLE001
            report["stored_dims"] = []
            report["dimension_drift"] = False
            report["problems"].append(f"drift check failed: {exc}")

        report["last_consolidation"] = self._last_consolidation
        report["last_consolidation_report"] = dict(self._last_consolidation_report)
        # The consolidation cadence: is the schedule alive, when does it
        # next run, how big is the undistilled backlog.  Additive-only —
        # the cadence never deletes, so this is safe to run hands-off.
        try:
            report["consolidation_cadence"] = _cadence_status(self)
        except Exception as exc:  # noqa: BLE001
            record_failure("memory.health_cadence", exc)
            report["consolidation_cadence"] = {}
        # The maintenance cadence: is the health()+auto-repair schedule
        # alive, when does it next run, what did the last run fix.
        try:
            report["maintenance_cadence"] = _maintenance_cadence_status(self)
        except Exception as exc:  # noqa: BLE001
            record_failure("memory.health_maintenance", exc)
            report["maintenance_cadence"] = {}
        report["degraded_recalls"] = len(self._health_events)
        report["recent_events"] = list(self._health_events[-10:])
        report["stats"] = dict(self.stats)
        report["weights"] = dict(self.weights)
        if report["problems"]:
            report["ok"] = False
        return report

    def repair_embeddings(self, *, dry_run: bool = False) -> dict[str, Any]:
        """Re-embed records whose vectors are missing or dimension-drifted.

        Additive repair: records are never touched, only their vectors are
        rebuilt with the current embedder. Fixes the state ``health()``
        reports as ``dimension_drift`` or ``records_missing_vectors`` —
        e.g. after switching the embedding provider. Never raises.
        """
        report: dict[str, Any] = {
            "dry_run": dry_run, "repaired": 0, "missing": 0,
            "drifted": 0, "failed": 0,
        }
        try:
            try:
                current_dims = int(self.embedder.dimensions)
            except Exception:  # noqa: BLE001
                current_dims = 0
            emb_table = VectorStore.TABLE
            rows = self.db.query(
                f"SELECT m.id, m.content, e.dim AS dim FROM memories m "
                f"LEFT JOIN \"{emb_table}\" e ON e.owner_id = m.id "
                "AND e.owner_type = 'memory'"
            )
            targets: list[tuple[str, str, str]] = []
            for row in rows:
                if not (row.get("content") or "").strip():
                    continue
                dim = row.get("dim")
                if dim is None:
                    report["missing"] += 1
                    targets.append((row["id"], row["content"], "missing"))
                elif current_dims and int(dim) != current_dims:
                    report["drifted"] += 1
                    targets.append((row["id"], row["content"], "drifted"))
            report["targets"] = len(targets)
            if dry_run:
                report["target_ids"] = [t[0] for t in targets[:20]]
                return report
            for record_id, content, _reason in targets:
                try:
                    vector = self.embedder.embed(content)
                    self.semantic.delete_owner(record_id)
                    embedding_id = self.semantic.put(
                        vector, record_id, space=self._embed_space())
                    self.db.execute(
                        "UPDATE memories SET embedding_id = ? WHERE id = ?",
                        (embedding_id, record_id),
                    )
                    report["repaired"] += 1
                except Exception as exc:  # noqa: BLE001
                    report["failed"] += 1
                    _log.warning("repair_embeddings: %s failed: %s",
                                 record_id, classify(exc).message)
        except Exception as exc:  # noqa: BLE001
            report["error"] = classify(exc).message
        return report

    def repair_fts(self, *, dry_run: bool = False) -> dict[str, Any]:
        """Rebuild the FTS keyword index from the ``memories`` table.

        Deletes every FTS document and repopulates from ``memories``
        (rowid + content), so orphaned documents vanish and records
        missing from FTS come back. Records are never touched — only
        the keyword index is rebuilt, so this is safe to run on a
        schedule. Fixes the state ``health()`` reports as
        ``records_missing_fts`` / ``orphan_fts_documents``. Never raises.
        """
        report: dict[str, Any] = {
            "dry_run": dry_run, "rebuilt": 0,
            "records_missing_fts": 0, "orphan_fts_documents": 0,
        }
        try:
            table = self.fts.table
            missing = self.db.query(
                f"SELECT m.id FROM memories m LEFT JOIN \"{table}\" f "
                "ON f.rowid = m.rowid WHERE f.rowid IS NULL"
            )
            report["records_missing_fts"] = len(missing)
            report["orphan_fts_documents"] = int(self.db.scalar(
                f"SELECT COUNT(*) FROM \"{table}\" WHERE rowid NOT IN "
                "(SELECT rowid FROM memories)",
                default=0) or 0)
            if dry_run:
                return report
            rows = self.db.query(
                "SELECT rowid, content FROM memories ORDER BY rowid")
            targets = [(int(r["rowid"]), [r["content"] or ""])
                       for r in rows if (r["content"] or "").strip()]
            report["rebuilt"] = self.fts.rebuild(lambda: iter(targets))
        except Exception as exc:  # noqa: BLE001
            report["error"] = classify(exc).message
        return report

    def auto_repair(self, *, dry_run: bool = False) -> dict[str, Any]:
        """Scheduled self-healing: FTS rebuild + embedding repair.

        Runs what ``health()`` reports as index drift —
        :meth:`repair_fts` then :meth:`repair_embeddings` — and
        returns the combined report. The maintenance cadence
        (:mod:`nomorals.memory.cadence`) runs this on a schedule; it
        is also safe to call by hand. Never raises.
        """
        report: dict[str, Any] = {"dry_run": dry_run, "ok": True}
        try:
            report["fts"] = self.repair_fts(dry_run=dry_run)
            report["embeddings"] = self.repair_embeddings(dry_run=dry_run)
        except Exception as exc:  # noqa: BLE001
            report["ok"] = False
            report["error"] = classify(exc).message
        return report

    def _summarize_episodes(self, contents: Sequence[str]) -> str:
        """Distil episodes. ``consolidation_summarizer_mode``: auto
        (default: router small-model hook, extractive fallback) | llm |
        extractive. The hook is ``consolidation_task_kind`` +
        ``consolidation_model_tier`` through the existing brain/router —
        provisioning a dedicated small model is a later area, this is
        the general hook it will plug into."""
        mode = self._mode("consolidation_summarizer_mode", "auto",
                          ("auto", "llm", "extractive"))
        corpus = "\n".join(f"- {c}" for c in contents)
        router = getattr(self.context, "router", None) if self.context else None
        if mode in ("auto", "llm") and router is not None:
            try:
                from ..llm.base import Message, SamplingParams

                kw: dict[str, Any] = {
                    "task_kind": str(self._setting(
                        "consolidation_task_kind", "judge") or "judge")}
                tier = str(self._setting(
                    "consolidation_model_tier", "") or "").strip()
                if tier:
                    kw["tier"] = tier
                response = brain_for(self.context).chat(
                    [
                        Message.system(
                            "Distil these notes into at most 5 durable "
                            "facts. One per line."),
                        Message.user(corpus[:8000]),
                    ],
                    SamplingParams(temperature=0.2, max_tokens=512),
                    **kw)
                if response.ok and response.text.strip():
                    return response.text.strip()
            except Exception as exc:  # noqa: BLE001 — degrade, never die
                record_failure("memory.summarize_episodes", exc)
        if mode == "llm":
            return ""
        return summarize(corpus, max_sentences=5)

    # ── retrieval over documents ─────────────────────────────────────────────
    def ingest_document(self, text: str, *, source: str = "",
                        chunk_tokens: int = 512,
                        contextual: bool = True) -> int:
        """Chunk a document into memory so its contents become recallable.

        ``contextual=True`` (default) prepends a document-context header to
        each chunk's *embedding text* — the implementable half of
        "contextual retrieval" (Anthropic) / "late chunking" (Jina): chunks
        embed with document-level context, so a chunk that says "he doubled
        the dose" still retrieves for "what did the vet say". The stored
        text stays raw; only the vector lane sees the header.
        """
        chunks = chunk_text(text, max_tokens=chunk_tokens, source=source)
        if not chunks:
            return 0
        header = ""
        if contextual:
            from .embeddings import contextualize_chunk
            header = contextualize_chunk(text, source=source)
        stored = 0
        for chunk in chunks:
            embed_text = f"{header}\n{chunk.text}" if header else chunk.text
            record_id = self.remember(
                chunk.text,
                kind=MemoryKind.EPISODE,
                source=source or "document",
                importance=0.45,
                embed_text=embed_text if header else None,
            )
            if record_id:
                stored += 1
        return stored

    # ── introspection ────────────────────────────────────────────────────────
    def counts_by_kind(self) -> dict[str, int]:
        rows = self.db.query("SELECT kind, COUNT(*) AS n FROM memories GROUP BY kind")
        return {r["kind"]: int(r["n"]) for r in rows}

    # ── recall weights (H-32) ────────────────────────────────────────────
    def _weight_mode(self, override: str = "") -> str:
        val = str(override or self._setting("weight_mode", "floor-ceiling")
                  or "floor-ceiling").strip().lower()
        return val if val in ("floor-ceiling", "floor-only",
                              "ceiling-only", "unbounded",
                              "frozen") else "floor-ceiling"

    def _sanitize_weights(self, weights: dict[str, float],
                          *, mode: str = "") -> dict[str, float]:
        """Finite, bounded, normalised weights — nan/inf can never enter.

        Bounds per ``weight_mode``; renormalisation is iterative so the
        floor/ceiling still hold after scaling to sum 1.
        """
        mode = self._weight_mode(mode)
        floor = float(self._setting("weight_floor", 0.02) or 0.0)
        ceiling = float(self._setting("weight_ceiling", 0.70) or 1.0)
        out: dict[str, float] = {}
        for key in DEFAULT_WEIGHTS:
            try:
                val = float((weights or {}).get(key, DEFAULT_WEIGHTS[key]))
            except (TypeError, ValueError):
                val = DEFAULT_WEIGHTS[key]
            if not math.isfinite(val):
                val = DEFAULT_WEIGHTS[key]
            out[key] = max(0.0, val)
        if mode == "unbounded":
            total = sum(out.values())
            if total <= 0:
                return dict(DEFAULT_WEIGHTS)
            return {k: round(v / total, 6) for k, v in out.items()}
        lo = floor if mode in ("floor-ceiling", "floor-only") else 0.0
        hi = ceiling if mode in ("floor-ceiling", "ceiling-only") else 1.0
        lo = min(lo, 1.0 / len(out))
        hi = max(hi, 1.0 / len(out))
        for _ in range(50):
            out = {k: min(hi, max(lo, v)) for k, v in out.items()}
            total = sum(out.values())
            if abs(total - 1.0) < 1e-9:
                break
            # Scale only the unclamped mass toward sum 1.
            free = {k: v for k, v in out.items() if lo < v < hi}
            clamped = sum(v for k, v in out.items() if k not in free)
            free_total = sum(free.values())
            if not free or free_total <= 0:
                out = {k: v / total for k, v in out.items()}
                break
            factor = (1.0 - clamped) / free_total
            for k in free:
                out[k] = free[k] * factor
        out = {k: min(hi, max(lo, v)) for k, v in out.items()}
        total = sum(out.values()) or 1.0
        return {k: round(v / total, 6) for k, v in out.items()}

    def _persist_weights(self) -> None:
        try:
            from .cadence import meta_set
            meta_set(self.db, "weights.current",
                     json.dumps(self.weights))
        except Exception as exc:  # noqa: BLE001
            record_failure("memory.persist_weights", exc)

    def _load_persisted_weights(self) -> dict[str, float]:
        try:
            from .cadence import meta_get
            raw = meta_get(self.db, "weights.current", "")
            data = json.loads(raw) if raw else {}
            return data if isinstance(data, dict) and data else {}
        except Exception:  # noqa: BLE001
            return {}

    def _audit_weights(self, *, actor: str, reason: str, mode: str,
                       before: dict, after: dict, requested: dict,
                       rejected: dict) -> None:
        audit_mode = self._mode("weight_audit_mode", "db",
                                ("db", "memory", "off"))
        if audit_mode == "off":
            return
        entry = {"at": time.time(), "actor": actor, "reason": reason,
                 "mode": mode, "before": before, "after": after,
                 "requested": requested, "rejected": rejected}
        if audit_mode == "memory":
            self._weight_audit_memory.append(entry)
            limit = int(self._setting("weight_audit_limit", 0) or 0)
            if limit > 0:
                del self._weight_audit_memory[:-limit]
            return
        try:
            self._ensure_governance_tables()
            self.db.execute(
                "INSERT INTO memory_weight_audit (at, actor, reason, mode,"
                " before_weights, after_weights, requested, rejected)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (entry["at"], actor, reason, mode, json.dumps(before),
                 json.dumps(after), json.dumps(requested, default=str),
                 json.dumps(rejected, default=str)))
            limit = int(self._setting("weight_audit_limit", 0) or 0)
            if limit > 0:
                self.db.execute(
                    "DELETE FROM memory_weight_audit WHERE id NOT IN"
                    " (SELECT id FROM memory_weight_audit"
                    "  ORDER BY id DESC LIMIT ?)", (limit,))
        except Exception as exc:  # noqa: BLE001
            record_failure("memory.audit_weights", exc)

    def tune_weights(self, updates: dict[str, float], *,
                     actor: str = "", reason: str = "",
                     mode: str = "") -> dict[str, float]:
        """Adjust recall weights (reflector) — bounded and audited (H-32).

        ``memory.weight_mode``: floor-ceiling (default) | floor-only |
        ceiling-only | unbounded (legacy) | frozen. Per-call step is
        capped by ``weight_max_step`` (0 = unlimited). Non-finite or
        non-numeric updates are rejected and recorded in the audit, never
        applied. Every call lands in the weight audit (db/memory/off)
        and tuned weights persist across restart by default.
        """
        return self.tune_weights_detail(
            updates, actor=actor, reason=reason, mode=mode)["weights"]

    def tune_weights_detail(self, updates: dict[str, float], *,
                            actor: str = "", reason: str = "",
                            mode: str = "") -> dict[str, Any]:
        mode = self._weight_mode(mode)
        before = dict(self.weights)
        requested: dict[str, Any] = {}
        rejected: dict[str, str] = {}
        if mode == "frozen":
            return {"ok": False, "weights": before, "before": before,
                    "mode": mode, "rejected": {"*": "weights frozen"},
                    "error": "weight_mode=frozen: tuning disabled"}
        max_step = float(self._setting("weight_max_step", 0.10) or 0.0)
        candidate = dict(self.weights)
        for key, value in (updates or {}).items():
            requested[key] = value
            if key not in candidate:
                rejected[key] = "unknown weight"
                continue
            try:
                val = float(value)
            except (TypeError, ValueError):
                rejected[key] = "not a number"
                continue
            if not math.isfinite(val):
                rejected[key] = "not finite (nan/inf rejected)"
                continue
            val = max(0.0, val)
            if max_step > 0 and mode != "unbounded":
                val = min(before[key] + max_step,
                          max(before[key] - max_step, val))
            candidate[key] = val
        self.weights = self._sanitize_weights(candidate, mode=mode)
        self._audit_weights(actor=actor, reason=reason, mode=mode,
                            before=before, after=dict(self.weights),
                            requested=requested, rejected=rejected)
        if bool(self._setting("weight_persist", True)):
            self._persist_weights()
        return {"ok": True, "weights": dict(self.weights),
                "before": before, "mode": mode, "rejected": rejected}

    def weight_history(self, *, limit: int = 0) -> list[dict[str, Any]]:
        """Weight-tuning audit trail, newest first. 0 = unlimited."""
        audit_mode = self._mode("weight_audit_mode", "db",
                                ("db", "memory", "off"))
        if audit_mode == "memory":
            rows = list(reversed(self._weight_audit_memory))
            return rows[:limit] if limit and limit > 0 else rows
        try:
            self._ensure_governance_tables()
            sql = ("SELECT * FROM memory_weight_audit ORDER BY id DESC")
            if limit and int(limit) > 0:
                sql += f" LIMIT {int(limit)}"
            out = []
            for row in self.db.query(sql):
                d = dict(row)
                for src, dst in (("before_weights", "before"),
                                 ("after_weights", "after"),
                                 ("requested", "requested"),
                                 ("rejected", "rejected")):
                    try:
                        d[dst] = json.loads(d.pop(src) or "{}")
                    except Exception:  # noqa: BLE001
                        d[dst] = {}
                out.append(d)
            return out
        except Exception as exc:  # noqa: BLE001
            record_failure("memory.weight_history", exc)
            return []

    def reset_weights(self, *, actor: str = "") -> dict[str, float]:
        before = dict(self.weights)
        self.weights = self._sanitize_weights(dict(DEFAULT_WEIGHTS))
        self._audit_weights(actor=actor, reason="reset",
                            mode=self._weight_mode(), before=before,
                            after=dict(self.weights),
                            requested=dict(DEFAULT_WEIGHTS), rejected={})
        if bool(self._setting("weight_persist", True)):
            self._persist_weights()
        return dict(self.weights)

    # ── provenance / explain / dashboard ─────────────────────────────────
    def provenance(self, record_id: str) -> dict[str, Any]:
        """Where a memory came from — live record or tombstone."""
        record = self.get(record_id)
        if record is None:
            for tomb in self.tombstones():
                if tomb["id"] == record_id:
                    return {"id": record_id, "state": "forgotten",
                            "kind": tomb.get("kind"),
                            "source": tomb.get("source"),
                            "origin": tomb.get("origin"),
                            "trust": tomb.get("trust"),
                            "forgotten_at": tomb.get("forgotten_at"),
                            "forget_reason": tomb.get("reason"),
                            "forget_actor": tomb.get("actor"),
                            "superseded_by": tomb.get("superseded_by"),
                            "tombstone_mode": tomb.get("mode"),
                            "restorable": tomb.get("restorable")}
            return {"id": record_id, "state": "unknown",
                    "error": "no live record or tombstone with that id"}
        md = record.metadata or {}
        from .scopes import scope_of
        return {
            "id": record.id, "state": "quarantined"
            if md.get("quarantined") else "live",
            "kind": record.kind, "content": record.content,
            "source": record.source, "origin": record.origin,
            "agent": record.agent, "session_id": record.session_id,
            "trust": record.trust,
            "provenance": md.get("provenance") or {},
            "scope": scope_of(record), "tags": record.tags,
            "importance": record.importance,
            "access_count": record.access_count,
            "created_at": record.created_at,
            "updated_at": record.updated_at,
            "private": bool(md.get("private")),
            "supersedes": md.get("supersedes"),
            "superseded_by": md.get("superseded_by"),
            "distilled_into": md.get("distilled_into"),
            "distilled_ids": md.get("distilled_ids"),
            "merged_ids": md.get("merged_ids"),
        }

    def explain(self, record_id: str, query: str = "") -> dict[str, Any]:
        """Why a record ranks where it does + where it came from."""
        record = self.get(record_id)
        if record is None:
            return self.provenance(record_id)
        semantic = lexical = 0.0
        lane = "no-query"
        if query:
            result = self.recall(query, limit=max(20, self.limit),
                                 explain=True, include_private=True,
                                 include_superseded=True,
                                 include_quarantined=True)
            for hit in result.records:
                if hit.id == record_id:
                    semantic, lexical = hit.semantic, hit.lexical
                    lane = (hit.explanation or {}).get("lane", "recall")
                    break
            else:
                lane = "not in recall top set for query"
        score, contributions = _explain_score(
            record, semantic=semantic, lexical=lexical,
            weights=self.weights, half_life_seconds=self.half_life)
        return {"id": record_id, "query": query, "lane": lane,
                "score": round(score, 5), "contributions": contributions,
                "weights": dict(self.weights),
                "provenance": self.provenance(record_id)}

    # ── converged recall strategies (wave 16) ────────────────────────
    def scoped(self, scope: str, *, purpose: str = "",
               created_by: str = "") -> ScopedMemoryView:
        """A named namespace view into this manager (character memory,
        department memories — namespaces, not shadow stores)."""
        return ScopedMemoryView(self, scope, purpose=purpose,
                                created_by=created_by)

    def attach_two_tier(self, two_tier: Any) -> Any:
        """Attach a TwoTierMemory specialist for the tiers strategy."""
        self.two_tier = two_tier
        return two_tier

    def convergence_report(self) -> dict[str, Any]:
        """The converged memory surface as this manager sees it:
        canonical owners, strategies, active backend + space, live
        namespaces. The map, as data, from the canonical truth."""
        report = canonical_surface()
        report["active"] = {
            "vector_backend": self.semantic.name,
            "embedder_space": self._embed_space(),
            "two_tier_attached": self.two_tier is not None,
        }
        return report

    def recall_strategy(self, strategy: str, query: str,
                        **kw: Any) -> dict[str, Any]:
        """Run one recall strategy by name; dict-shaped result.

        ``strategy`` is canonical/tiers/hybrid/total/deep (aliases
        accepted — see :mod:`nomorals.memory.convergence`). Same
        dispatch as ``recall(..., strategy=...)``; this form also
        surfaces the strategy extras (tier texts, fused hits,
        cross-chat lines) at top level.
        """
        result = self.recall(query, strategy=strategy, **kw)
        return {
            "strategy": result.strategy,
            "query": result.query,
            "elapsed_ms": round(result.elapsed_ms, 3),
            "records": [r.to_dict() for r in result.records],
            "texts": result.texts,
            **result.strategy_result,
        }

    def _recall_via_strategy(self, strategy: str, query: str,
                             **kw: Any) -> RecallResult:
        """Dispatch a non-canonical strategy inside the manager.

        Every strategy keeps its specialist depth; scope/trust/
        provenance truth stays the manager's. A strategy failure
        degrades to canonical recall with the failure named in
        ``strategy_result`` — failures teach, recall never dies.
        """
        started = time.perf_counter()
        limit = kw.get("limit") or self.limit
        scope = kw.get("scope", "")
        try:
            if strategy == "deep":
                from .deep_recall import recall_deep
                deep_kw = {k: v for k, v in kw.items()
                           if k in ("kind", "scope", "origin",
                                    "trust_filter", "include_private",
                                    "include_superseded")}
                deep = recall_deep(self, query, limit=limit, **deep_kw)
                return RecallResult(
                    records=list(deep.records), query=query,
                    elapsed_ms=(time.perf_counter() - started) * 1000,
                    strategy="deep",
                    strategy_result={
                        "hops": deep.hops,
                        "expansion_terms": list(deep.expansion_terms),
                        "fallback": deep.fallback})
            if strategy == "total":
                unified = self.unified_recall(
                    query, limit=limit, scope=scope,
                    current_chat=(kw.get("origin", "")[5:]
                                  if str(kw.get("origin", ""))
                                  .startswith("chat:") else ""))
                records = [r for r in (self.get(str(m.get("id", "")))
                                       for m in unified.get("memories", []))
                           if r is not None]
                return RecallResult(
                    records=records, query=query,
                    elapsed_ms=(time.perf_counter() - started) * 1000,
                    strategy="total", strategy_result=dict(unified))
            if strategy == "tiers":
                return self._recall_tiers(query, limit=limit, kw=kw,
                                          started=started)
            if strategy == "hybrid":
                return self._recall_hybrid(query, limit=limit, kw=kw,
                                           started=started)
        except Exception as exc:  # noqa: BLE001 — degrade, never die
            _log.warning("recall strategy %s failed; canonical floor",
                         strategy, exc_info=True)
            self._note_health_event(f"strategy:{strategy}", str(exc))
            floor = self.recall(query, **kw)
            floor.strategy = strategy
            floor.strategy_result = {
                "fallback": f"{strategy} strategy failed: {exc}; "
                            "canonical recall served"}
            return floor
        raise ValueError(f"unhandled recall strategy {strategy!r}")

    def _recall_tiers(self, query: str, *, limit: int,
                      kw: dict[str, Any],
                      started: float) -> RecallResult:
        """Tiers strategy: facts before events (direct questions),
        events before facts (temporal), over canonical records; an
        attached TwoTierMemory contributes its distilled tiers as
        strategy extras with provenance."""
        from .tiers import _DIRECT_Q_RE, _TEMPORAL_RE
        facts_first = not (query and _TEMPORAL_RE.search(query)
                           and not _DIRECT_Q_RE.search(query))
        base = self.recall(query, **{**kw, "limit": max(limit * 2, limit)})
        fact_kinds = {MemoryKind.FACT, MemoryKind.PREFERENCE,
                      MemoryKind.DECISION, MemoryKind.RELATIONSHIP,
                      MemoryKind.SKILL, MemoryKind.LESSON}
        facts = [r for r in base.records if r.kind in fact_kinds]
        events = [r for r in base.records if r.kind not in fact_kinds]
        ordered = (facts + events) if facts_first else (events + facts)
        extras: dict[str, Any] = {
            "facts_first": facts_first,
            "fact_ids": [r.id for r in facts],
            "event_ids": [r.id for r in events],
            "two_tier_attached": self.two_tier is not None,
        }
        if self.two_tier is not None:
            tier_result = self.two_tier.recall(query, limit=limit)
            extras["tier_texts"] = list(tier_result.texts)
            extras["tier_facts_first"] = bool(tier_result.facts_first)
        return RecallResult(
            records=ordered[:limit], query=query,
            elapsed_ms=(time.perf_counter() - started) * 1000,
            strategy="tiers", strategy_result=extras)

    def _recall_hybrid(self, query: str, *, limit: int,
                       kw: dict[str, Any],
                       started: float) -> RecallResult:
        """Hybrid strategy: RRF fusion (memory.hybrid.hybrid_search)
        of the manager's own semantic lane and FTS/BM25 lane, then
        the manager's scope/private/superseded gates on the fused
        order — fusion is a strategy, gating truth stays canonical."""
        from .hybrid import hybrid_search
        scope = normalize_scope(kw.get("scope", ""))
        overfetch = max(limit * 4, limit)

        def _gate(record: MemoryRecord | None) -> MemoryRecord | None:
            if record is None:
                return None
            if scope and not record_matches_scope(record, scope):
                return None
            if not kw.get("include_private") and _is_private(record):
                return None
            if not kw.get("include_superseded") and \
                    (record.metadata or {}).get("superseded_by"):
                return None
            if kw.get("kind") and record.kind != kw["kind"]:
                return None
            return record

        def vector_fn(q: str, n: int) -> list[tuple[str, str]]:
            vector = self.embedder.embed(q)
            out: list[tuple[str, str]] = []
            for hit in self.semantic.search(
                    vector, limit=n, space=self._embed_space()):
                record = _gate(self.get(hit.owner_id))
                if record is not None:
                    out.append((record.id, record.content))
            return out

        def bm25_fn(q: str, n: int) -> list[tuple[str, str]]:
            hits = self.fts.search(q, limit=n)
            if not hits:
                return []
            placeholders = ", ".join("?" for _ in hits)
            rows = self.db.query(
                f"SELECT rowid, id FROM memories "
                f"WHERE rowid IN ({placeholders})",
                [h.rowid for h in hits])
            rowid_to_id = {row["rowid"]: row["id"] for row in rows}
            out = []
            for hit in hits:
                record = _gate(self.get(rowid_to_id.get(hit.rowid, "")))
                if record is not None:
                    out.append((record.id, record.content))
            return out

        fused = hybrid_search(query, vector_fn=vector_fn,
                              bm25_fn=bm25_fn, limit=overfetch)
        records = [r for r in (self.get(h.id) for h in fused)
                   if r is not None][:limit]
        if not records:  # both lanes dry: canonical floor (recency)
            floor = self.recall(query, **kw)
            records = floor.records
        return RecallResult(
            records=records, query=query,
            elapsed_ms=(time.perf_counter() - started) * 1000,
            strategy="hybrid",
            strategy_result={
                "fused_hits": [h.to_dict() for h in fused],
                "scope": scope})

    # ── total recall: every chat, every surface ─────────────────────
    def ingest_message(self, message: Any, *, is_owner: bool = False) -> dict[str, Any]:
        """Remember one message from any surface (gateway choke point)."""
        from . import total_recall as _tr
        return _tr.ingest_message(self.db, message,
                                  settings=getattr(self, 'memory_settings', None),
                                  is_owner=is_owner)

    def index_conversations(self, *, limit: int = 0) -> dict[str, Any]:
        """Backfill-index the existing conversation log (unlimited)."""
        from . import total_recall as _tr
        return _tr.index_conversations(self.db, settings=getattr(self, 'memory_settings', None),
                                       limit=limit)

    def search_conversations(self, query: str, **kw: Any) -> dict[str, Any]:
        """Search every remembered conversation (person/chat/topic/time)."""
        from . import total_recall as _tr
        kw.setdefault("settings", getattr(self, "memory_settings", None))
        return _tr.search_conversations(self.db, query, **kw)

    def unified_recall(self, query: str, **kw: Any) -> dict[str, Any]:
        """Memories + conversations merged, natural cross-chat lines."""
        from . import total_recall as _tr
        kw.setdefault("settings", getattr(self, "memory_settings", None))
        return _tr.unified_recall(self, query, **kw)

    def chat_context(self, chat_key: str) -> dict[str, Any]:
        """Per-chat context model: profile, people, recent, sharing."""
        from . import total_recall as _tr
        return _tr.chat_context(self.db, chat_key, settings=getattr(self, 'memory_settings', None))

    def chats_overview(self, *, limit: int = 0) -> dict[str, Any]:
        """Every chat Devon remembers."""
        from . import total_recall as _tr
        return _tr.chats_overview(self.db, settings=getattr(self, 'memory_settings', None),
                                  limit=limit)

    def conversation_thread(self, chat_key: str, **kw: Any) -> dict[str, Any]:
        from . import total_recall as _tr
        return _tr.conversation_thread(self.db, chat_key, **kw)

    def dashboard(self) -> dict[str, Any]:
        """One-glance memory health: counts, trust, scopes, weights,
        tombstones, cadence, degraded recalls. Never raises."""
        health = self.health()
        by_trust: dict[str, int] = {}
        try:
            for row in self.db.query(
                    "SELECT trust, COUNT(*) AS n FROM memories"
                    " GROUP BY trust"):
                by_trust[str(row["trust"] or "(legacy)")] = int(row["n"])
        except Exception:  # noqa: BLE001
            pass
        try:
            from .scopes import scopes_summary
            scopes = scopes_summary(self)
        except Exception:  # noqa: BLE001
            scopes = {}
        tombs = self.tombstones()
        _tr_counts: dict[str, Any] = {}
        try:
            from . import total_recall as _tr
            _ov = _tr.chats_overview(self.db, settings=getattr(self, 'memory_settings', None))
            _tr_counts = {"chats_remembered": _ov["count"],
                          "messages_remembered": _ov["total_messages"]}
        except Exception:  # noqa: BLE001
            _tr_counts = {}
        return {
            "total_recall": _tr_counts,
            "ok": health.get("ok"), "problems": health.get("problems"),
            "records": health.get("records"),
            "by_kind": health.get("by_kind"), "by_trust": by_trust,
            "scopes": scopes,
            "vectors": health.get("vectors"),
            "vector_backend": health.get("vector_backend"),
            "fts_documents": health.get("fts_documents"),
            "dimension_drift": health.get("dimension_drift"),
            "weights": dict(self.weights),
            "weight_mode": self._weight_mode(),
            "weight_audit_entries": len(self.weight_history()),
            "trust_mode": self._mode(
                "trust_mode", "strict",
                ("strict", "legacy", "explicit", "permissive")),
            "tombstones": len(tombs),
            "tombstone_mode": self._tombstone_mode(),
            "tombstone_retention_days": float(
                self._setting("tombstone_retention_days", 0) or 0),
            "consolidate_forget_mode": self._mode(
                "consolidate_forget_mode", "tombstoned",
                ("tombstoned", "dry-run", "confirm-required",
                 "additive-only", "legacy")),
            "last_consolidation_report":
                health.get("last_consolidation_report"),
            "consolidation_cadence": health.get("consolidation_cadence"),
            "maintenance_cadence": health.get("maintenance_cadence"),
            "degraded_recalls": health.get("degraded_recalls"),
            "core_blocks": self.core_blocks.stats_snapshot(),
            "stats": dict(self.stats),
            "convergence": self.convergence_report(),
        }

    def correct(self, record_id: str, new_content: str, *,
                actor: str = "", mode: str = "") -> dict[str, Any]:
        """Correct a memory: supersede (default, audit trail kept) or
        in-place rewrite — ``memory.correction_mode`` picks, ``mode``
        overrides per call."""
        mode = str(mode or self._setting("correction_mode", "supersede")
                   or "supersede").strip().lower()
        old = self.get(record_id)
        if old is None:
            return {"ok": False, "error": f"no memory with id {record_id}"}
        if mode == "in-place":
            n = self.update(record_id, content=new_content)
            return {"ok": bool(n), "id": record_id, "mode": mode}
        from .scopes import scope_of
        new_id = self.supersede(
            record_id, new_content, source="user:correction",
            kind=old.kind, importance=old.importance,
            tags=old.tags, scope=scope_of(old),
            origin=old.origin, session_id=old.session_id,
            metadata={"corrected_by": actor} if actor else {})
        return {"ok": bool(new_id), "id": new_id,
                "superseded": record_id, "mode": "supersede"}

    def rehearse(self, *, limit: int | None = None,
                 mode: str = "") -> dict[str, Any]:
        """Spaced rehearsal: boost fading durable records so they stay
        recallable. ``memory.rehearsal_mode``: spaced (default) |
        access-only | off. limit None -> setting (0 = unlimited)."""
        mode = str(mode or self._setting("rehearsal_mode", "spaced")
                   or "spaced").strip().lower()
        if mode in ("off", "access-only"):
            return {"ok": True, "mode": mode, "rehearsed": 0,
                    "note": "rehearsal disabled by mode"
                    if mode == "off" else
                    "access-only: recall touch is the rehearsal"}
        if limit is None:
            limit = int(self._setting("rehearsal_limit", 0) or 0)
        now = time.time()
        rows = self.db.query(
            "SELECT id, importance, decay, created_at, kind, metadata"
            " FROM memories WHERE kind IN ('fact','preference','skill',"
            "'decision','relationship')")
        due: list[tuple[float, str]] = []
        for row in rows:
            record = MemoryRecord.from_row({**row, "content": ""})
            if (record.metadata or {}).get("quarantined"):
                continue
            if (record.metadata or {}).get("superseded_by"):
                continue
            strength = record.recency(self.half_life, now) \
                * max(record.importance, 0.05)
            if strength < 0.5:
                due.append((strength, row["id"]))
        due.sort()
        chosen = [rid for _s, rid in
                  (due[:limit] if limit and limit > 0 else due)]
        if chosen:
            self._touch(chosen)
            placeholders = ", ".join("?" for _ in chosen)
            self.db.execute(
                f"UPDATE memories SET decay = MIN(1.0, decay + 0.1)"
                f" WHERE id IN ({placeholders})", chosen)
        return {"ok": True, "mode": mode, "rehearsed": len(chosen),
                "rehearsed_ids": chosen, "due": len(due)}

    def export_records(self, *, limit: int | None = None,
                       include_tombstones: bool = False,
                       include_private: bool = True) -> dict[str, Any]:
        """Portable record dump. limit None -> memory.export_limit
        (0 = unlimited, default). Import via backup.import_records."""
        if limit is None:
            limit = int(self._setting("export_limit", 0) or 0)
        fetch = int(limit) if limit and int(limit) > 0 else 10**9
        result = self.recall("", limit=fetch,
                             include_private=include_private,
                             include_superseded=True,
                             include_quarantined=True)
        out: dict[str, Any] = {
            "exported_at": time.time(),
            "records": [r.to_dict() for r in result.records],
        }
        if include_tombstones:
            out["tombstones"] = self.tombstones()
        return out

    def stats_snapshot(self) -> dict[str, Any]:
        return {
            **self.stats,
            "last_context_recall": dict(self._last_context_recall),
            "records": self.repo.count(),
            "vectors": self.semantic.count(),
            "vector_backend": self.semantic.name,
            "fts_documents": self.fts.count(),
            "by_kind": self.counts_by_kind(),
            "weights": dict(self.weights),
            "embedder": self.embedder.stats_snapshot(),
        }


def join_tags(tags: Any, *, max_tags: int = 0) -> str:
    """Normalize tags into a comma-joined canonical string.

    Accepts a list or an already-joined string; lowercases, trims, drops
    empties and duplicates, preserves first-seen order. ``max_tags``
    caps the count when > 0; 0 (default) is unlimited — the old hard
    8-tag cap is now ``memory.max_tags``.
    """
    if not tags:
        return ""
    if isinstance(tags, str):
        parts: list[str] = tags.split(",")
    else:
        try:
            parts = [str(t) for t in tags]
        except TypeError:
            return ""
    seen: list[str] = []
    for part in parts:
        tag = part.strip().lower()
        if tag and tag not in seen:
            seen.append(tag)
        if max_tags and max_tags > 0 and len(seen) >= max_tags:
            break
    return ",".join(seen)
