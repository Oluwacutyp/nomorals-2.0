"""Two-tier memory architecture (Khoj pattern) — build-map #36.

Wave 16 convergence: the tiers are a recall *strategy* inside the
canonical ``MemoryManager`` (``recall(strategy="tiers")`` /
``recall_strategy("tiers", ...)``), not a parallel memory truth.
This module keeps the specialist depth — event chunks, distilled
facts, session notes — and attaches to the manager via
:meth:`TwoTierMemory.attach_to`; scope/trust/provenance truth stays
the manager's. Standalone construction remains fully supported
(MCP server, proofs): convergence removes duplicate truth, never
capability.

Tier 1 — EventStore: conversation events split into ~256-token recursive
chunks (never mid-sentence), embedded and vector-searched for temporal /
contextual recall ("what did we discuss last Tuesday?").

Tier 2 — FactStore: atomic first-person facts maintained by a dedicated
extraction agent (the "Muninn" pattern: an LLM returns
``MemoryUpdates(create, supersede)`` per exchange). Facts rank first for
direct questions ("what's my girlfriend's name?"). Facts version through
auditable supersede chains — never silently overwritten.

This is semantic fact distillation, NOT the entity/keyword extraction in
``nomorals/memory/extract.py`` — different job, different module.
"""

from __future__ import annotations

import json
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Sequence

from ..core.ids import new_id
from ..core.limits import register_cap
from ..core.logging_setup import get_logger
from ..storage.db import Database
from ..storage.vectors import VectorStore
from .embeddings import Embedder
from .vector_backends import VectorBackend, select_vector_backend

_log = get_logger(__name__)

__all__ = [
    "EventStore",
    "FactStore",
    "Fact",
    "MemoryUpdates",
    "TwoTierMemory",
    "TwoTierRecall",
    "distill_facts",
    "two_tier_db_path",
]

# ~256 tokens ≈ ~1000 characters. Chunks never split mid-sentence.
#: Most chars in one tier chunk. Registered cap (slice 31);
#: 0 = no chunking (the whole text is one chunk).
_CHUNK_MAX_CHARS = register_cap(
    "NM_MEMORY_CHUNK_MAX_CHARS", 1000, area="memory",
    what="most chars in one memory tier chunk (0 = no chunking)")

_SENTENCE_RE = re.compile(r"(?<=[.!?…])\s+(?=[A-Z0-9\"'“(\[])")
_CLAUSE_RE = re.compile(r"(?<=[,;:])\s+")

# Direct questions — facts rank first for these.
_DIRECT_Q_RE = re.compile(
    r"\b(what'?s|what is|who'?s|who is|when'?s|when is|where'?s|where is|"
    r"how old is|do i|am i|is my|are my|my (name|birthday|age|favorite|"
    r"favourite|wife|husband|girlfriend|boyfriend|job|address|phone))\b",
    re.IGNORECASE,
)

# Temporal/contextual questions — events carry these.
_TEMPORAL_RE = re.compile(
    r"\b(last|yesterday|tuesday|wednesday|monday|discuss|talked about|"
    r"conversation|we (said|discussed|talked))\b",
    re.IGNORECASE,
)


def _space_of(embedder: Embedder) -> str:
    """Embedder-space tag of the most recent batch ("" if untracked).

    Stored tier vectors carry this tag and tier search filters on it,
    so hashing-fallback vectors are never compared against provider
    vectors fitted to the same dimension.
    """
    return getattr(embedder, "last_space", "") or ""


def two_tier_db_path(settings: Any = None) -> Path:
    """Home-dir path for the two-tier store, honoring runtime settings."""
    if settings is not None:
        home = getattr(settings, "home_path", None)
        if home:
            return Path(home) / "memory" / "two_tier.db"
    return Path.home() / ".nomorals" / "memory" / "two_tier.db"


def _init_vector_table(db: Database) -> None:
    """The embeddings table the vector backends need. Self-contained so the
    two-tier DB never depends on the main DB's migrations."""
    db.execute(
        """CREATE TABLE IF NOT EXISTS embeddings (
               id         TEXT PRIMARY KEY,
               owner_type TEXT NOT NULL,
               owner_id   TEXT NOT NULL,
               model      TEXT NOT NULL,
               dim        INTEGER NOT NULL,
               norm       REAL NOT NULL DEFAULT 0,
               vector     BLOB NOT NULL,
               created_at REAL NOT NULL
           )""")
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_embeddings_owner "
        "ON embeddings(owner_type, owner_id)")


def _split_sentences(text: str) -> list[str]:
    """Split into sentences; fall back to clause and hard splits."""
    text = (text or "").strip()
    if not text:
        return []
    parts = [p.strip() for p in _SENTENCE_RE.split(text) if p.strip()]
    out: list[str] = []
    for part in parts:
        if len(part) <= _CHUNK_MAX_CHARS:
            out.append(part)
            continue
        # Long sentence: try clause boundaries, then hard split.
        clauses = [c.strip() for c in _CLAUSE_RE.split(part) if c.strip()]
        if len(clauses) > 1 and all(len(c) <= _CHUNK_MAX_CHARS for c in clauses):
            out.extend(clauses)
        else:
            # 0 = no chunking: a zero step would raise in range().
            step = _CHUNK_MAX_CHARS or len(part)
            for i in range(0, len(part), step):
                piece = part[i:i + step].strip()
                if piece:
                    out.append(piece)
    return out


def chunk_text(text: str, max_chars: int = _CHUNK_MAX_CHARS) -> list[str]:
    """Pack sentences into chunks of at most ``max_chars``. Never splits
    mid-sentence (mid-clause only when a single sentence overflows).

    ``max_chars <= 0`` means no chunking: the whole text is one chunk
    (slice 31 — the old code treated 0 as "a chunk per sentence", and
    ``_split_sentences`` would have raised on a zero range step)."""
    if not max_chars:
        stripped = (text or "").strip()
        return [stripped] if stripped else []
    sentences = _split_sentences(text)
    chunks: list[str] = []
    current: list[str] = []
    current_len = 0
    for sent in sentences:
        extra = len(sent) + (1 if current else 0)
        if current and current_len + extra > max_chars:
            chunks.append(" ".join(current))
            current, current_len = [sent], len(sent)
        else:
            current.append(sent)
            current_len += extra
    if current:
        chunks.append(" ".join(current))
    return chunks


# ── Tier 1: events ───────────────────────────────────────────────────────────


@dataclass
class EventHit:
    chunk_id: str
    text: str
    ts: float
    score: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {"chunk_id": self.chunk_id, "text": self.text,
                "ts": self.ts, "score": round(self.score, 4)}


class EventStore:
    """Tier 1: chunked conversation events with vector search."""

    def __init__(self, db: Database, *, embedder: Embedder | None = None,
                 vector_preference: str | None = None) -> None:
        self.db = db
        self.embedder = embedder or Embedder(provider="hashing")
        self._init_schema()
        # VectorStore first: it owns the embeddings table. The backend
        # wraps the shared instance (same pattern as MemoryManager).
        self._vectors = VectorStore(db)
        self.vectors: VectorBackend = select_vector_backend(
            db, owner_type="tier_event", preference=vector_preference,
            vectors=self._vectors)

    def _init_schema(self) -> None:
        _init_vector_table(self.db)
        self.db.execute(
            """CREATE TABLE IF NOT EXISTS tier_events (
                   id TEXT PRIMARY KEY,
                   chunk TEXT NOT NULL,
                   ts REAL NOT NULL,
                   tags TEXT NOT NULL DEFAULT ''
               )""")
        self.db.execute(
            "CREATE INDEX IF NOT EXISTS idx_tier_events_ts ON tier_events(ts)")

    def record_event(self, text: str, *, ts: float | None = None,
                     tags: str = "") -> list[str]:
        """Chunk + embed + store one exchange. Returns chunk ids."""
        text = (text or "").strip()
        if not text:
            return []
        now = ts if ts is not None else time.time()
        chunks = chunk_text(text)
        if not chunks:
            return []
        vectors = self.embedder.embed_many(chunks)
        ids = [new_id() for _ in chunks]
        with self.db.transaction():
            for cid, chunk, vec in zip(ids, chunks, vectors):
                self.db.execute(
                    "INSERT INTO tier_events (id, chunk, ts, tags) VALUES (?,?,?,?)",
                    (cid, chunk, now, tags or ""))
                self.vectors.put(vec, cid, space=_space_of(self.embedder))
        return ids

    def search_events(self, query: str, *, since: float | None = None,
                      limit: int = 5) -> list[EventHit]:
        """Vector search over event chunks, newest-aware."""
        query = (query or "").strip()
        if not query:
            return []
        vector = self.embedder.embed(query)
        hits = self.vectors.search(
            vector, limit=limit * 4, space=_space_of(self.embedder))
        if not hits:
            return []
        ids = [h.owner_id for h in hits]
        placeholders = ",".join("?" for _ in ids)
        rows = self.db.query(
            f"SELECT id, chunk, ts FROM tier_events WHERE id IN ({placeholders})",
            ids)
        by_id = {r["id"]: r for r in rows}
        out: list[EventHit] = []
        for h in hits:
            row = by_id.get(h.owner_id)
            if row is None:
                continue
            if since is not None and float(row["ts"]) < since:
                continue
            out.append(EventHit(chunk_id=h.owner_id, text=str(row["chunk"]),
                                ts=float(row["ts"]), score=h.score))
            if len(out) >= limit:
                break
        return out

    def count(self) -> int:
        return int(self.db.scalar("SELECT COUNT(*) FROM tier_events",
                                  default=0) or 0)


# ── Tier 2: facts ────────────────────────────────────────────────────────────


@dataclass
class Fact:
    """One atomic first-person fact. Versions via ``supersedes`` chain.

    Bi-temporal (the Zep/Graphiti pattern): ``valid_from``/``valid_to`` is
    the T timeline (when the fact was true in the world);
    ``created_at``/``closed_at`` is the T′ timeline (when the system
    learned it / closed it). Superseded facts are closed, never deleted —
    auditable history, and "what was believed when" stays answerable.
    """
    id: str
    text: str
    confidence: float = 0.7
    source_ts: float = field(default_factory=time.time)
    supersedes: str | None = None
    active: bool = True
    created_at: float = field(default_factory=time.time)
    valid_from: float = 0.0  # when this became the believed truth
    valid_to: float | None = None  # when superseded; None = current
    closed_at: float | None = None  # T′ close: when the system retired this version

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "text": self.text,
                "confidence": round(self.confidence, 3),
                "source_ts": self.source_ts, "supersedes": self.supersedes,
                "active": self.active, "created_at": self.created_at,
                "valid_from": self.valid_from, "valid_to": self.valid_to,
                "closed_at": self.closed_at}


@dataclass
class FactHit:
    fact: Fact
    score: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        d = self.fact.to_dict()
        d["score"] = round(self.score, 4)
        return d


class FactStore:
    """Tier 2: atomic facts with auditable supersede chains."""

    def __init__(self, db: Database, *, embedder: Embedder | None = None,
                 vector_preference: str | None = None) -> None:
        self.db = db
        self.embedder = embedder or Embedder(provider="hashing")
        self._init_schema()
        self._vectors = VectorStore(db)
        self.vectors: VectorBackend = select_vector_backend(
            db, owner_type="tier_fact", preference=vector_preference,
            vectors=self._vectors)

    def _init_schema(self) -> None:
        _init_vector_table(self.db)
        self.db.execute(
            """CREATE TABLE IF NOT EXISTS tier_facts (
                   id TEXT PRIMARY KEY,
                   text TEXT NOT NULL,
                   confidence REAL NOT NULL DEFAULT 0.7,
                   source_ts REAL NOT NULL,
                   supersedes TEXT,
                   active INTEGER NOT NULL DEFAULT 1,
                   created_at REAL NOT NULL,
                   valid_from REAL NOT NULL DEFAULT 0,
                   valid_to REAL
               )""")
        # Migrate older DBs: add temporal columns, backfill valid_from.
        for col, ddl in (("valid_from", "REAL NOT NULL DEFAULT 0"),
                         ("valid_to", "REAL"),
                         ("closed_at", "REAL")):
            try:
                self.db.execute(
                    f"ALTER TABLE tier_facts ADD COLUMN {col} {ddl}")
            except Exception:  # noqa: BLE001 — column already exists
                pass
        self.db.execute(
            "UPDATE tier_facts SET valid_from = created_at "
            "WHERE valid_from = 0")
        self.db.execute(
            "CREATE INDEX IF NOT EXISTS idx_tier_facts_active ON tier_facts(active)")

    def add_fact(self, text: str, *, confidence: float = 0.7,
                 source_ts: float | None = None) -> Fact:
        text = (text or "").strip()
        if not text:
            raise ValueError("fact text must not be empty")
        now = time.time()
        fact = Fact(id=new_id(), text=text,
                    confidence=max(0.0, min(1.0, confidence)),
                    source_ts=source_ts if source_ts is not None else now,
                    created_at=now, valid_from=now)
        # Embedding is slow (model server / router round-trip) and must NOT
        # run inside the transaction: with the write agents an open
        # transaction serializes every other writer. Embed first; if it
        # raises, nothing is stored — the same outcome as a rollback.
        vector = self.embedder.embed(text)
        with self.db.transaction():
            self.db.execute(
                """INSERT INTO tier_facts
                   (id, text, confidence, source_ts, supersedes, active,
                    created_at, valid_from, valid_to)
                   VALUES (?,?,?,?,?,1,?,?,NULL)""",
                (fact.id, fact.text, fact.confidence, fact.source_ts,
                 None, fact.created_at, now))
            self.vectors.put(vector, fact.id,
                             space=_space_of(self.embedder))
        return fact

    def get_fact(self, fact_id: str) -> Fact | None:
        row = self.db.query_one(
            "SELECT * FROM tier_facts WHERE id = ?", (fact_id,))
        return self._row_to_fact(row) if row else None

    @staticmethod
    def _row_to_fact(row: dict[str, Any]) -> Fact:
        closed = row.get("closed_at")
        return Fact(
            id=str(row["id"]), text=str(row["text"]),
            confidence=float(row["confidence"]),
            source_ts=float(row["source_ts"]),
            supersedes=str(row["supersedes"]) if row["supersedes"] else None,
            active=bool(row["active"]), created_at=float(row["created_at"]),
            valid_from=float(row.get("valid_from") or row["created_at"]),
            valid_to=(float(row["valid_to"])
                      if row.get("valid_to") is not None else None),
            closed_at=(float(closed) if closed is not None else None))

    def supersede_fact(self, old_id: str, new_text: str, *,
                       confidence: float = 0.7) -> Fact:
        """Version a fact: old goes inactive, new links back. The chain is
        auditable via :meth:`history`. Never silently overwrites."""
        old = self.get_fact(old_id)
        if old is None:
            raise ValueError(f"unknown fact {old_id!r}")
        if not old.active:
            raise ValueError(
                f"fact {old_id!r} is already superseded — refusing to fork "
                "the chain; supersede the current head instead")
        new = self.add_fact(new_text, confidence=confidence)
        with self.db.transaction():
            # Both timelines close together: T (valid_to) says when the
            # world changed; T′ (closed_at) says when the system learned
            # it. The old version stays readable forever — auditable,
            # never deleted.
            self.db.execute(
                "UPDATE tier_facts SET active = 0, valid_to = ?, "
                "closed_at = ? WHERE id = ?",
                (new.created_at, new.created_at, old_id))
            self.db.execute(
                "UPDATE tier_facts SET supersedes = ? WHERE id = ?",
                (old_id, new.id))
        new.supersedes = old_id
        old.active = False
        old.valid_to = new.created_at
        old.closed_at = new.created_at
        return new

    def history(self, fact_id: str) -> list[Fact]:
        """The full version chain for one fact, oldest first."""
        chain: list[Fact] = []
        seen: set[str] = set()
        current = self.get_fact(fact_id)
        while current is not None and current.id not in seen:
            seen.add(current.id)
            chain.append(current)
            current = (self.get_fact(current.supersedes)
                       if current.supersedes else None)
        chain.reverse()
        return chain

    def as_of(self, query: str, when: float, *, limit: int = 5) -> list[Fact]:
        """What was believed about ``query`` at time ``when`` (unix ts).

        Returns the facts whose [valid_from, valid_to) interval contains
        ``when``, ranked by vector similarity. The Zep pattern: time as a
        queryable dimension.
        """
        hits = self.search_facts(query, limit=limit * 4, active_only=False)
        out = []
        for h in hits:
            f = h.fact
            if f.valid_from <= when and (f.valid_to is None or when < f.valid_to):
                out.append(f)
            if len(out) >= limit:
                break
        return out

    def timeline(self, query: str, *, limit: int = 10) -> list[Fact]:
        """How the belief about ``query`` evolved, oldest first.

        Walks the supersede chains of the top matches — "what changed and
        when" as a first-class query.
        """
        hits = self.search_facts(query, limit=limit, active_only=False)
        seen: set[str] = set()
        facts: list[Fact] = []
        for h in hits:
            for f in self.history(h.fact.id):
                if f.id not in seen:
                    seen.add(f.id)
                    facts.append(f)
        facts.sort(key=lambda f: f.valid_from)
        return facts[:limit]

    def search_facts(self, query: str, *, limit: int = 5,
                     active_only: bool = True) -> list[FactHit]:
        query = (query or "").strip()
        if not query:
            return []
        vector = self.embedder.embed(query)
        hits = self.vectors.search(
            vector, limit=limit * 4, space=_space_of(self.embedder))
        if not hits:
            return []
        ids = [h.owner_id for h in hits]
        placeholders = ",".join("?" for _ in ids)
        rows = self.db.query(
            f"SELECT * FROM tier_facts WHERE id IN ({placeholders})", ids)
        by_id = {str(r["id"]): r for r in rows}
        out: list[FactHit] = []
        for h in hits:
            row = by_id.get(h.owner_id)
            if row is None:
                continue
            fact = self._row_to_fact(row)
            if active_only and not fact.active:
                continue
            out.append(FactHit(fact=fact, score=h.score))
            if len(out) >= limit:
                break
        # Confidence-weighted re-rank: a confident fact beats a vague near-match.
        out.sort(key=lambda fh: (fh.score * (0.5 + 0.5 * fh.fact.confidence)),
                 reverse=True)
        return out

    def active_count(self) -> int:
        return int(self.db.scalar(
            "SELECT COUNT(*) FROM tier_facts WHERE active = 1", default=0) or 0)


# ── Muninn: the extraction agent contract ────────────────────────────────────

MUNINN_SYSTEM = """You are Muninn, a memory-extraction service for a personal AI.\
 You read ONE conversation exchange (user message + assistant reply) and\
 distill durable first-person facts about the user.

RULES:
1. Output ONLY a JSON object: {"create": [{"text": "<fact>", "confidence": 0.0-1.0}],\
 "supersede": [{"old_id": "<id>", "text": "<replacement fact>", "confidence": 0.0-1.0}]}
2. Facts are ATOMIC and FIRST-PERSON: "my girlfriend's name is Ada",\
 "I prefer morning briefings", "my dog died in 2024". One claim per fact.
3. Only DURABLE facts — things that will still be true next month.\
 Skip greetings, chit-chat, one-off tasks, and anything said tentatively.
4. No duplicates: if EXISTING FACTS already cover it, create nothing.
5. SUPERSEDE when the exchange contradicts an existing fact: the old fact\
 stays in history, the new one becomes current. Use the exact old_id.
6. Confidence: 0.9+ for explicit statements ("my name is X"), 0.6-0.8 for\
 strong implications, below 0.6 don't create the fact at all.
7. Empty result is fine: {"create": [], "supersede": []} when nothing durable\
 was said. Never invent facts to fill the lists."""

MUNINN_USER_TEMPLATE = """EXISTING FACTS (id: text):
{facts}

EXCHANGE:
{exchange}

Distill durable first-person facts. JSON only."""


@dataclass
class MemoryUpdates:
    """What the extraction agent wants changed this turn."""
    create: list[dict[str, Any]] = field(default_factory=list)
    supersede: list[dict[str, Any]] = field(default_factory=list)

    def empty(self) -> bool:
        return not self.create and not self.supersede

    def to_dict(self) -> dict[str, Any]:
        return {"create": self.create, "supersede": self.supersede}


def distill_facts(exchange_text: str, *,
                  llm_fn: Callable[[str], str] | None = None,
                  existing_facts: Sequence[Fact] | None = None) -> MemoryUpdates:
    """Run the Muninn extraction pass over one exchange.

    ``llm_fn`` takes the full prompt and returns the model's raw text.
    ``None`` → empty updates (never blocks, never guesses). Parse failures
    → empty updates, logged. Never raises.
    """
    if llm_fn is None:
        return MemoryUpdates()
    exchange = (exchange_text or "").strip()
    if not exchange:
        return MemoryUpdates()
    facts_block = "\n".join(
        f"- {f.id}: {f.text}" for f in (existing_facts or [])) or "(none)"
    prompt = (MUNINN_SYSTEM + "\n\n"
              + MUNINN_USER_TEMPLATE.format(facts=facts_block,
                                            exchange=exchange[:6000]))
    try:
        raw = llm_fn(prompt)
    except Exception as exc:  # noqa: BLE001 — extraction never blocks chat
        _log.warning("muninn llm_fn failed: %s", exc)
        return MemoryUpdates()
    return _parse_updates(raw)


def _parse_updates(raw: str) -> MemoryUpdates:
    """Defensive parse of the model's JSON. Garbage → empty updates."""
    try:
        text = (raw or "").strip()
        # Tolerate code fences.
        fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
        if fence:
            text = fence.group(1)
        else:
            start, end = text.find("{"), text.rfind("}")
            if start == -1 or end <= start:
                raise ValueError("no JSON object found")
            text = text[start:end + 1]
        data = json.loads(text)
        if not isinstance(data, dict):
            raise ValueError("top-level JSON is not an object")
    except Exception as exc:  # noqa: BLE001
        _log.warning("muninn parse failed: %s", exc)
        return MemoryUpdates()
    updates = MemoryUpdates()
    for item in (data.get("create") or []):
        if not isinstance(item, dict):
            continue
        fact_text = str(item.get("text") or "").strip()
        if not fact_text:
            continue
        try:
            conf = float(item.get("confidence", 0.7))
        except (TypeError, ValueError):
            conf = 0.7
        if conf < 0.6:  # below the creation bar
            continue
        updates.create.append({"text": fact_text,
                               "confidence": max(0.0, min(1.0, conf))})
    for item in (data.get("supersede") or []):
        if not isinstance(item, dict):
            continue
        old_id = str(item.get("old_id") or "").strip()
        fact_text = str(item.get("text") or "").strip()
        if not old_id or not fact_text:
            continue
        try:
            conf = float(item.get("confidence", 0.7))
        except (TypeError, ValueError):
            conf = 0.7
        updates.supersede.append({"old_id": old_id, "text": fact_text,
                                  "confidence": max(0.0, min(1.0, conf))})
    return updates


# ── facade ───────────────────────────────────────────────────────────────────


@dataclass
class TwoTierRecall:
    query: str
    facts: list[FactHit] = field(default_factory=list)
    events: list[EventHit] = field(default_factory=list)
    facts_first: bool = True
    elapsed_ms: float = 0.0
    hybrid_hits: list[Any] = field(default_factory=list)  # RRF-fused, opt-in

    @property
    def texts(self) -> list[str]:
        """Merged answer order: facts first for direct questions."""
        ordered = (self.facts + self.events) if self.facts_first \
            else (self.events + self.facts)
        return [h.fact.text if isinstance(h, FactHit) else h.text
                for h in ordered]

    def to_dict(self) -> dict[str, Any]:
        return {"query": self.query, "facts_first": self.facts_first,
                "elapsed_ms": round(self.elapsed_ms, 3),
                "facts": [h.to_dict() for h in self.facts],
                "events": [h.to_dict() for h in self.events]}


class TwoTierMemory:
    """The two-tier specialist: the manager's ``tiers`` strategy store.

    Attach to a MemoryManager with :meth:`attach_to` (or the
    manager's ``two_tier=`` constructor argument) so tier recall is
    dispatched inside the canonical truth; standalone use keeps
    working exactly as before.
    """

    #: Namespace identity under the memory department.
    namespace = "memory.tiers"
    strategy = "tiers"

    def __init__(self, db: Database | str | Path | None = None, *,
                 embedder: Embedder | None = None,
                 llm_fn: Callable[[str], str] | None = None,
                 settings: Any = None,
                 hybrid_index_factory: Callable[[], Any] | None = None,
                 ) -> None:
        """Create two-tier memory.

        ``hybrid_index_factory`` builds the BM25 mirror on first hybrid
        recall (lazy — no index exists until ``hybrid=True`` is asked
        for). The composition root passes a factory that wires the
        real documents/ types into
        :class:`nomorals.memory.hybrid.HybridMemoryIndex`; None means
        the BM25 lane degrades honestly to [] (vector-only recall).
        """
        if db is None:
            path = two_tier_db_path(settings)
            path.parent.mkdir(parents=True, exist_ok=True)
            db = Database(path)
        elif isinstance(db, (str, Path)):
            db = Database(db)
        self.db = db
        self.embedder = embedder or Embedder(provider="hashing")
        self.llm_fn = llm_fn
        self._hybrid_index_factory = hybrid_index_factory
        self.events = EventStore(db, embedder=self.embedder)
        self.facts = FactStore(db, embedder=self.embedder)
        self.session = SessionMemory(db)
        self._lock = threading.RLock()
        self.stats = {"observed": 0, "distilled": 0, "distill_errors": 0}

    def attach_to(self, manager: Any) -> "TwoTierMemory":
        """Attach as ``manager``'s tiers-strategy specialist."""
        manager.attach_two_tier(self)
        return self

    def provenance(self) -> dict[str, Any]:
        """Namespace + embedder-space provenance of this store."""
        return {
            "namespace": self.namespace,
            "strategy": self.strategy,
            "canonical": "nomorals.memory.manager.MemoryManager",
            "embedder_space": _space_of(self.embedder),
            "stats": dict(self.stats),
        }

    # ── write path ───────────────────────────────────────────────────────
    def observe(self, exchange_text: str, *, tags: str = "",
                distill: bool = True) -> list[str]:
        """Record the exchange as events (sync, fast) and queue fact
        distillation on a daemon thread (never blocks chat). Never raises."""
        try:
            chunk_ids = self.events.record_event(exchange_text, tags=tags)
        except Exception as exc:  # noqa: BLE001
            _log.warning("two-tier observe failed: %s", exc)
            return []
        self.stats["observed"] += 1
        if distill and self.llm_fn is not None and (exchange_text or "").strip():
            threading.Thread(
                target=self._distill_async,
                args=((exchange_text or "").strip(),),
                name="two-tier-distill", daemon=True,
            ).start()
        return chunk_ids

    def _distill_async(self, exchange_text: str) -> None:
        try:
            with self._lock:
                existing = [h.fact for h in
                            self.facts.search_facts(exchange_text, limit=10)]
            updates = distill_facts(exchange_text, llm_fn=self.llm_fn,
                                    existing_facts=existing)
            if not updates.empty():
                self.apply_updates(updates)
                self.stats["distilled"] += 1
        except Exception as exc:  # noqa: BLE001
            self.stats["distill_errors"] += 1
            _log.warning("two-tier distill failed: %s", exc)

    def apply_updates(self, updates: MemoryUpdates) -> dict[str, int]:
        """Apply a MemoryUpdates batch to the FactStore. Never raises."""
        done = {"created": 0, "superseded": 0, "skipped": 0}
        with self._lock:
            for item in updates.create:
                try:
                    self.facts.add_fact(item["text"],
                                        confidence=float(item.get("confidence", 0.7)))
                    done["created"] += 1
                except Exception as exc:  # noqa: BLE001
                    _log.warning("two-tier create failed: %s", exc)
                    done["skipped"] += 1
            for item in updates.supersede:
                try:
                    self.facts.supersede_fact(
                        item["old_id"], item["text"],
                        confidence=float(item.get("confidence", 0.7)))
                    done["superseded"] += 1
                except Exception as exc:  # noqa: BLE001
                    _log.warning("two-tier supersede failed: %s", exc)
                    done["skipped"] += 1
        return done

    # ── read path ────────────────────────────────────────────────────────
    def recall(self, query: str, *, limit: int = 8,
               hybrid: bool = False) -> TwoTierRecall:
        """Query both tiers. Facts rank first for direct questions
        ("what's my girlfriend's name?"); events lead for temporal context
        ("what did we discuss last Tuesday?").

        ``hybrid=True`` additionally fuses a BM25 keyword lane via RRF —
        opt-in, additive; the default vector path is unchanged.
        """
        started = time.perf_counter()
        query = (query or "").strip()
        facts_first = True
        if query and _TEMPORAL_RE.search(query) and not _DIRECT_Q_RE.search(query):
            facts_first = False
        fact_hits = self.facts.search_facts(query, limit=limit)
        event_hits = self.events.search_events(query, limit=limit)
        # Retrieval-time conflict resolution: current facts win, history
        # stays visible (Mem0 pattern — facts never deleted, only superseded).
        fact_hits = resolve_conflicts(fact_hits)
        hybrid_hits: list[Any] = []
        if hybrid and query:
            hybrid_hits = self.hybrid_recall(query, limit=limit)
        return TwoTierRecall(
            query=query, facts=fact_hits, events=event_hits,
            facts_first=facts_first,
            elapsed_ms=(time.perf_counter() - started) * 1000.0,
            hybrid_hits=hybrid_hits)

    def close(self) -> None:
        try:
            self.db.close()
        except Exception:  # noqa: BLE001
            pass

    # ── hybrid retrieval (opt-in) ────────────────────────────────────────
    def _hybrid_index(self) -> Any:
        """Lazy BM25 mirror of facts+events. Built on first hybrid recall."""
        if self.__dict__.get("_hybrid_idx") is None:
            from .hybrid import HybridMemoryIndex
            if self._hybrid_index_factory is not None:
                idx = self._hybrid_index_factory()
            else:
                # No factories injected: the BM25 lane degrades to []
                # (HybridMemoryIndex raises on use; callers catch it).
                idx = HybridMemoryIndex()
            self._sync_hybrid_index(idx)
            self.__dict__["_hybrid_idx"] = idx
        else:
            self._sync_hybrid_index(self.__dict__["_hybrid_idx"])
        return self.__dict__["_hybrid_idx"]

    def _sync_hybrid_index(self, idx: Any) -> None:
        """Index any facts/events the BM25 mirror hasn't seen yet."""
        try:
            rows = self.db.query(
                "SELECT id, text FROM tier_facts")
            for r in rows:
                uid = f"fact:{r['id']}"
                if uid not in idx._indexed:
                    idx.index_unit(uid, "fact", str(r["text"]))
            rows = self.db.query(
                "SELECT id, chunk AS text FROM tier_events")
            for r in rows:
                uid = f"event:{r['id']}"
                if uid not in idx._indexed:
                    idx.index_unit(uid, "event", str(r["text"]))
        except Exception:  # noqa: BLE001
            _log.debug("hybrid index sync failed", exc_info=True)

    def hybrid_recall(self, query: str, limit: int = 8) -> list[Any]:
        """Vector + BM25 fused with RRF. Never raises."""
        try:
            from .hybrid import hybrid_search
            idx = self._hybrid_index()

            def vector_fn(q: str, n: int) -> list[tuple[str, str]]:
                out: list[tuple[str, str]] = []
                for h in self.facts.search_facts(q, limit=n):
                    out.append((f"fact:{h.fact.id}", h.fact.text))
                for h in self.events.search_events(q, limit=n):
                    out.append((f"event:{h.chunk_id}", h.text))
                return out

            return hybrid_search(
                query, vector_fn=vector_fn,
                bm25_fn=lambda q, n: idx.bm25_search(q, limit=n),
                limit=limit)
        except Exception:  # noqa: BLE001
            _log.debug("hybrid recall failed", exc_info=True)
            return []

    # ── block-level addressability (Roam pattern) ────────────────────────
    def resolve_id(self, unit_id: str) -> dict[str, Any] | None:
        """Deep-link any memory unit by id: facts, event chunks, session
        notes, typed entities. Returns {kind, id, text} or None."""
        uid = (unit_id or "").strip()
        if not uid:
            return None
        try:
            fact = self.facts.get_fact(uid)
            if fact is not None:
                return {"kind": "fact", "id": fact.id, "text": fact.text,
                        "active": fact.active,
                        "valid_from": fact.valid_from,
                        "valid_to": fact.valid_to}
            row = self.db.query_one(
                "SELECT id, chunk AS text, ts FROM tier_events WHERE id = ?",
                (uid,))
            if row is not None:
                return {"kind": "event", "id": str(row["id"]),
                        "text": str(row["text"]), "ts": float(row["ts"])}
            row = self.db.query_one(
                "SELECT id, session_id, text FROM tier_session WHERE id = ?",
                (uid,))
            if row is not None:
                return {"kind": "session", "id": str(row["id"]),
                        "text": str(row["text"]),
                        "session_id": str(row["session_id"])}
        except Exception:  # noqa: BLE001
            _log.debug("resolve_id failed for %s", uid, exc_info=True)
        return None


# ── Session-scoped episodic memory (Mem0 pattern) ─────────────────────────────
# Not every chat detail is permanent. SessionMemory holds transient episodic
# notes that auto-expire — the "what were we just talking about" layer.
# Facts never deleted, only superseded (the ADD-only rule lives in FactStore).

SESSION_TTL_S = 24 * 3600  # session notes expire after a day by default


class SessionMemory:
    """Ephemeral per-session notes with TTL. Auto-expires; never permanent."""

    def __init__(self, db: Any, *, ttl_s: float = SESSION_TTL_S) -> None:
        self.db = db
        self.ttl_s = ttl_s
        try:
            db.execute(
                """CREATE TABLE IF NOT EXISTS tier_session (
                       id TEXT PRIMARY KEY,
                       session_id TEXT NOT NULL,
                       text TEXT NOT NULL,
                       created_at REAL NOT NULL,
                       expires_at REAL NOT NULL
                   )""")
            db.execute(
                "CREATE INDEX IF NOT EXISTS idx_tier_session_sid "
                "ON tier_session(session_id, expires_at)")
        except Exception:  # noqa: BLE001 — a broken db must not break chat
            _log.debug("session table setup failed", exc_info=True)

    def remember(self, session_id: str, text: str,
                 *, ttl_s: float | None = None) -> str:
        """Store a transient note. Returns the note id. Never raises."""
        try:
            text = (text or "").strip()
            if not text or not session_id:
                return ""
            now = time.time()
            nid = new_id()
            self.db.execute(
                "INSERT INTO tier_session "
                "(id, session_id, text, created_at, expires_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (nid, session_id, text, now,
                 now + (ttl_s if ttl_s is not None else self.ttl_s)))
            return nid
        except Exception:  # noqa: BLE001 — episodic notes never break chat
            _log.debug("session remember failed", exc_info=True)
            return ""

    def recall(self, session_id: str, *, limit: int = 10) -> list[str]:
        """Live notes for this session, newest first. Never raises."""
        try:
            self.prune()
            rows = self.db.query(
                "SELECT text FROM tier_session "
                "WHERE session_id = ? AND expires_at > ? "
                "ORDER BY created_at DESC LIMIT ?",
                (session_id, time.time(), limit))
            return [str(r["text"]) for r in rows]
        except Exception:  # noqa: BLE001
            _log.debug("session recall failed", exc_info=True)
            return []

    def prune(self) -> int:
        """Delete expired notes. Returns the count removed. Never raises."""
        try:
            cur = self.db.execute(
                "DELETE FROM tier_session WHERE expires_at <= ?",
                (time.time(),))
            return cur.rowcount if cur else 0
        except Exception:  # noqa: BLE001
            return 0


def resolve_conflicts(fact_hits: list[Any]) -> list[Any]:
    """Retrieval-time conflict resolution (Mem0 pattern).

    When a superseded fact and its replacement both match a query, the
    current fact wins — but the superseded one stays visible in
    ``fact.history`` so Devon can answer "what did I believe in March?".
    Facts never deleted, only superseded; contradictions resolve at query
    time, not write time.
    """
    seen_ids: set[str] = set()
    out: list[Any] = []
    for hit in fact_hits:
        fact = getattr(hit, "fact", hit)
        fid = str(getattr(fact, "id", ""))
        if fid and fid in seen_ids:
            continue
        if fid:
            seen_ids.add(fid)
        # A superseded (inactive) fact only surfaces when its replacement
        # didn't match — the active one always wins ties by sort order.
        out.append(hit)
    # Active facts first, then by confidence — the current belief leads,
    # history follows.
    out.sort(key=lambda h: (
        0 if getattr(getattr(h, "fact", h), "active", True) else 1,
        -(getattr(getattr(h, "fact", h), "confidence", 0.5) or 0.5),
    ))
    return out
