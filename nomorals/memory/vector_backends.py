"""Pluggable vector-search backends for semantic recall.

Recall quality lives or dies on the vector substrate. Three backends behind
one contract (:class:`VectorBackend`), evaluated on quality and simplicity
rather than fame:

* **sqlite-vec** — the primary. ``vec0`` virtual tables live *inside* the
  existing SQLite database file: same WAL, same backup story, ACID with the
  memory rows, zero new servers and zero new file formats. Pure-C extension
  (~200-500KB), exact KNN with cosine/L2/L1 metrics, int8/binary quantization
  available. For personal-memory scale (thousands to low hundreds of thousands
  of vectors) exact search is the right index — ANN only pays past ~1M vectors
  or ~1k QPS. Needs the ``sqlite-vec`` pip package plus a Python build that
  allows extension loading.
* **usearch** — HNSW approximate index for the large-memory end. SIMD-tuned
  C++, Apache-2.0, persists as a sidecar file next to the database. Faster
  than FAISS-flat by an order of magnitude where it matters, at the cost of
  approximate (not exact) neighbours and a second file to back up.
* **legacy** — the existing :class:`nomorals.storage.vectors.VectorStore`
  (pure-Python / numpy / native-C++ paths). Always available, zero new
  dependencies. The honest fallback, not a strawman: it is also the referee —
  backend-parity tests compare every other backend against it.

Selection is fail-open by contract: ``auto`` picks the first available backend
in preference order (sqlite-vec → usearch → legacy). Asking for a named backend
that is not installed fails fast with the exact ``pip install`` command —
never a silent downgrade, because a silent downgrade is how you debug recall
quality for a week.

The keyword lane (SQLite FTS5, :class:`nomorals.storage.fts.FTSIndex`) is
untouched: semantic recall complements it, it does not replace it. Vectors
blur exact identifiers; FTS catches them.

Embedder spaces: vectors from different embedders (hashing fallback vs a
semantic provider, or two providers) fitted to the same dimension are NOT
comparable. ``put``/``search`` therefore accept a ``space`` tag (see
:meth:`nomorals.memory.embeddings.Embedder.last_space`); a search with a
space only returns vectors stored under that space, plus legacy untagged
rows (``""``/``"default"``, written before tagging existed — unknown
provenance, kept recallable and re-tagged on rewrite/repair rather than
orphaned). Omitting ``space`` preserves the historical unfiltered
behaviour for callers that do not track embedder identity.
"""

from __future__ import annotations

import math
import os
import struct
import threading
import time
from abc import ABC, abstractmethod
from collections.abc import Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from typing import Any

from ..compat import load_optional
from ..core.errors import StorageError, ValidationError
from ..core.logging_setup import get_logger
from ..storage.db import Database
from ..storage.vectors import VectorStore
from .spaces import (
    UNTAGGED_SPACES,
    SpaceMismatchError,
    assert_space_compatible,
    is_untagged,
    normalize_space,
    space_matches,
)

__all__ = [
    "BACKEND_NAMES",
    "LegacyStoreBackend",
    "SqliteVecBackend",
    "StorageVectorBackend",
    "USearchBackend",
    "VectorBackend",
    "VectorHit",
    "WisdomVectorBackend",
    "adapt_vector_backend",
    "available_backends",
    "select_vector_backend",
]

_log = get_logger(__name__)

_sqlite_vec = load_optional("sqlite_vec")
_usearch_index = load_optional("usearch.index")
_np = load_optional("numpy")


@dataclass
class VectorHit:
    """One neighbour returned by a vector backend."""

    id: str
    owner_type: str
    owner_id: str
    score: float
    model: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "owner_type": self.owner_type,
            "owner_id": self.owner_id,
            "score": round(self.score, 6),
            "model": self.model,
        }


def _normalize(vector: Sequence[float]) -> list[float]:
    """L2-normalize. Empty vectors are a caller bug — fail fast."""
    values = [float(v) for v in vector]
    if not values:
        raise ValidationError("cannot store an empty vector")
    norm = math.sqrt(sum(v * v for v in values))
    if norm == 0.0:
        return values
    return [v / norm for v in values]


#: Backwards-compatible private aliases. The comparability rule itself
#: lives in ONE place now — :mod:`nomorals.memory.spaces` (wave 16
#: convergence); this module no longer keeps its own copy of the truth.
_UNTAGGED = UNTAGGED_SPACES
_space_matches = space_matches


def _pack_f32(values: Sequence[float]) -> bytes:
    """sqlite-vec wire format for float32 vectors: raw little-endian floats."""
    return struct.pack(f"<{len(values)}f", *values)


class VectorBackend(ABC):
    """Contract every semantic-recall vector store honours.

    ``owner_id`` is the memory record id; ``owner_type`` is fixed to
    ``"memory"`` by convention so one database can host several vector users
    without their vectors colliding.
    """

    name: str = "backend"

    def __init__(self, db: Database, *, owner_type: str = "memory",
                 truncate_dims: int = 0) -> None:
        self._db = db
        self.owner_type = owner_type
        #: Matryoshka truncation (0 = off): store only the first N
        #: dimensions. Matryoshka-trained embedders (Qwen3-Embedding,
        #: jina-v3, BGE-M3) order dimensions by importance, so 1024→512
        #: halves storage at a small quality cost. Applies to writes and
        #: to query vectors, so mixed-dimension stores stay aligned.
        self.truncate_dims = max(0, int(truncate_dims))

    def _truncate(self, vector: Sequence[float]) -> list[float]:
        if self.truncate_dims > 0 and len(vector) > self.truncate_dims:
            return list(vector[: self.truncate_dims])
        return list(vector)

    # ── availability ─────────────────────────────────────────────────────
    @classmethod
    @abstractmethod
    def available(cls) -> tuple[bool, str]:
        """(is_available, human-readable reason). Never raises."""
        ...  # pragma: no cover - contract only

    @property
    def install_hint(self) -> str:
        return ""

    # ── writes ───────────────────────────────────────────────────────────
    @abstractmethod
    def put(self, vector: Sequence[float], owner_id: str, *,
            space: str = "") -> str:
        """Store one vector; returns the backend's record id.

        ``space`` tags which embedder produced the vector; searches
        carrying a space never compare against other spaces.
        """
        ...  # pragma: no cover - contract only

    def put_many(self, items: Sequence[tuple[Sequence[float], str]], *,
                 space: str = "") -> list[str]:
        """Store several ``(vector, owner_id)`` pairs. Defaults to one-by-one."""
        return [self.put(vector, owner_id, space=space)
                for vector, owner_id in items]

    @abstractmethod
    def delete(self, record_id: str) -> int:
        """Delete by backend record id. Returns rows removed."""
        ...  # pragma: no cover - contract only

    @abstractmethod
    def delete_owner(self, owner_id: str) -> int:
        """Delete every vector belonging to ``owner_id``. Returns rows removed."""
        ...  # pragma: no cover - contract only

    # ── reads ────────────────────────────────────────────────────────────
    @abstractmethod
    def search(
        self, vector: Sequence[float], *, limit: int = 10,
        min_score: float = -1.0, space: str = ""
    ) -> list[VectorHit]:
        """Top-``limit`` neighbours by cosine similarity, best first.

        With ``space`` set, only vectors stored under that embedder
        space (plus legacy untagged rows) are compared — cross-space
        cosine scores are meaningless and must not pollute ranking.
        """
        ...  # pragma: no cover - contract only

    @abstractmethod
    def count(self) -> int:
        """Number of vectors held for this backend's owner type."""
        ...  # pragma: no cover - contract only

    def stats_snapshot(self) -> dict[str, Any]:
        return {"backend": self.name}


# ── legacy: the existing VectorStore ──────────────────────────────────────────


class LegacyStoreBackend(VectorBackend):
    """The pre-existing :class:`VectorStore` (pure-Python / numpy / native).

    Always available, zero new dependencies. Wraps the caller's store instance
    when one is supplied so statistics stay coherent with existing introspection.
    """

    name = "legacy"

    def __init__(
        self,
        db: Database,
        *,
        owner_type: str = "memory",
        vectors: VectorStore | None = None,
        model: str = "default",
        truncate_dims: int = 0,
    ) -> None:
        super().__init__(db, owner_type=owner_type,
                         truncate_dims=truncate_dims)
        self._store = vectors if vectors is not None else VectorStore(db)
        self.model = model

    @classmethod
    def available(cls) -> tuple[bool, str]:
        return (True, "built in — no extra dependency")

    def put(self, vector: Sequence[float], owner_id: str, *,
            space: str = "") -> str:
        # The legacy store's model column IS the space tag.
        return self._store.put(
            self._truncate(vector), owner_type=self.owner_type,
            owner_id=str(owner_id), model=space or self.model
        )

    def put_many(self, items: Sequence[tuple[Sequence[float], str]], *,
                 space: str = "") -> list[str]:
        return self._store.put_many(
            [(self._truncate(vector), self.owner_type, str(owner_id))
             for vector, owner_id in items],
            model=space or self.model,
        )

    def delete(self, record_id: str) -> int:
        return self._store.delete(record_id)

    def delete_owner(self, owner_id: str) -> int:
        return self._store.delete_owner(self.owner_type, str(owner_id))

    def search(
        self, vector: Sequence[float], *, limit: int = 10,
        min_score: float = -1.0, space: str = ""
    ) -> list[VectorHit]:
        # Space filtering happens after scoring, so fetch every row
        # that can pass the filter — filtering a top-`limit` slice
        # would silently return fewer neighbours than exist.
        fetch = limit
        if space:
            fetch = max(limit, int(self._db.scalar(
                f'SELECT COUNT(*) FROM "{VectorStore.TABLE}" '
                "WHERE owner_type = ? AND "
                "(COALESCE(model, '') IN ('', 'default') OR model = ?)",
                (self.owner_type, space), default=0)))
        hits = self._store.search(
            self._truncate(vector), limit=fetch, owner_type=self.owner_type,
            min_score=min_score
        )
        return [
            VectorHit(
                id=h.id,
                owner_type=h.owner_type,
                owner_id=h.owner_id,
                score=h.score,
                model=h.model,
            )
            for h in hits
            if _space_matches(h.model, space)
        ][:limit]

    def count(self) -> int:
        rows = self._db.query(
            f'SELECT COUNT(*) AS n FROM "{VectorStore.TABLE}" WHERE owner_type = ?',
            (self.owner_type,),
        )
        return int(rows[0]["n"]) if rows else 0

    def stats_snapshot(self) -> dict[str, Any]:
        spaces: dict[str, int] = {}
        try:
            for row in self._db.query(
                    f'SELECT model, COUNT(*) AS n FROM "{VectorStore.TABLE}" '
                    "WHERE owner_type = ? GROUP BY model",
                    (self.owner_type,)):
                spaces[str(row["model"])] = int(row["n"])
        except Exception:  # noqa: BLE001 — stats never break recall
            spaces = {}
        return {"backend": self.name, "spaces": spaces,
                **self._store.stats_snapshot()}


# ── sqlite-vec: the primary backend ──────────────────────────────────────────


def _probe_sqlite_vec() -> tuple[bool, str]:
    """Prove vec0 actually works on this interpreter. Never raises."""
    import sqlite3

    if _sqlite_vec is None:
        return (False, "sqlite-vec is not installed")
    conn = None
    try:
        conn = sqlite3.connect(":memory:")
        _sqlite_vec.load(conn)
        conn.execute("CREATE VIRTUAL TABLE _probe USING vec0(x float[4] distance_metric=cosine)")
        conn.execute("INSERT INTO _probe(rowid, x) VALUES (1, ?)", (_pack_f32([1.0, 0.0, 0.0, 0.0]),))
        rows = conn.execute(
            "SELECT distance FROM _probe WHERE x MATCH ? AND k = 1", (_pack_f32([1.0, 0.0, 0.0, 0.0]),)
        ).fetchall()
        if not rows:
            return (False, "vec0 probe query returned no rows")
        return (True, "sqlite-vec vec0 ready")
    except Exception as exc:  # noqa: BLE001 - probe must never raise; the reason is the product
        return (False, f"vec0 probe failed: {exc}")
    finally:
        if conn is not None:
            with suppress(Exception):  # noqa: BLE001 - teardown only
                conn.close()


class SqliteVecBackend(VectorBackend):
    """sqlite-vec ``vec0`` tables inside the existing database file.

    One virtual table per embedding dimension (``memory_vec_<dim>``), so a
    provider change that alters dimensions degrades into a fresh table rather
    than a corrupt index. Vectors are stored cosine-normalized; search returns
    ``1 - cosine_distance`` so scores agree with the legacy backend to ~1e-6.

    Extension loading is per-connection and :class:`Database` pools
    thread-local connections, so each connection is loaded once, lazily, the
    first time this backend touches it. This reaches ``db._connection()``
    because ``Database`` exposes no public raw-connection hook — the
    alternative (a second connection to the same file) cannot see ``:memory:``
    databases at all.
    """

    name = "sqlite-vec"
    _TABLE_PREFIX = "memory_vec_"
    #: Side table mapping (dim, rowid) -> embedder space tag. vec0
    #: tables have no room for per-row metadata beyond the partition
    #: key, so the tag lives here; rows absent from it are legacy
    #: untagged vectors.
    _SPACES_TABLE = "memory_vec_spaces"

    def __init__(self, db: Database, *, owner_type: str = "memory", model: str = "default",
                 truncate_dims: int = 0) -> None:
        super().__init__(db, owner_type=owner_type, truncate_dims=truncate_dims)
        self.model = model
        self._lock = threading.RLock()
        # id()s of connections already carrying the extension. Database retains
        # every connection it opens, so ids stay stable for the db's lifetime.
        self._loaded_conns: set[int] = set()
        self.stats = {"puts": 0, "searches": 0, "search_seconds": 0.0}

    @classmethod
    def available(cls) -> tuple[bool, str]:
        return _probe_sqlite_vec()

    @property
    def install_hint(self) -> str:
        return "pip install sqlite-vec"

    # ── extension handling ───────────────────────────────────────────────
    def _ensure_loaded(self) -> None:
        ok, reason = type(self).available()
        if not ok:
            raise StorageError(f"sqlite-vec backend unavailable: {reason}. {self.install_hint}")
        conn = self._db._connection()  # noqa: SLF001 - no public raw-connection hook exists
        with self._lock:
            if id(conn) in self._loaded_conns:
                return
            try:
                _sqlite_vec.load(conn)
            except Exception as exc:  # noqa: BLE001 - surface as a storage error with context
                raise StorageError(f"could not load sqlite-vec extension: {exc}") from exc
            self._loaded_conns.add(id(conn))

    # ── table management ─────────────────────────────────────────────────
    def _table(self, dim: int) -> str:
        if dim <= 0:
            raise ValidationError(f"invalid vector dimension {dim}")
        name = f"{self._TABLE_PREFIX}{dim}"
        self._ensure_loaded()
        self._db.execute(
            f'CREATE VIRTUAL TABLE IF NOT EXISTS "{name}" USING vec0('
            f"owner_id TEXT PARTITION KEY, embedding float[{dim}] distance_metric=cosine)"
        )
        return name

    def _tables(self) -> list[tuple[str, int]]:
        """Existing (table, dim) pairs. Shadow tables (``*_chunks`` …) excluded."""
        rows = self._db.query(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name LIKE ?",
            (f"{self._TABLE_PREFIX}%",),
        )
        out: list[tuple[str, int]] = []
        for row in rows:
            suffix = row["name"][len(self._TABLE_PREFIX):]
            if suffix.isdigit():
                out.append((row["name"], int(suffix)))
        return out

    def _ensure_spaces_table(self) -> None:
        self._db.execute(
            f'CREATE TABLE IF NOT EXISTS "{self._SPACES_TABLE}" ('
            "dim INTEGER NOT NULL, rowid INTEGER NOT NULL, "
            "space TEXT NOT NULL, PRIMARY KEY (dim, rowid))"
        )

    def _space_of(self, dim: int) -> dict[int, str]:
        if not self._db.table_exists(self._SPACES_TABLE):
            return {}
        return {
            int(row["rowid"]): str(row["space"])
            for row in self._db.query(
                f'SELECT rowid, space FROM "{self._SPACES_TABLE}" '
                "WHERE dim = ?", (dim,))
        }

    # ── writes ───────────────────────────────────────────────────────────
    def put(self, vector: Sequence[float], owner_id: str, *,
            space: str = "") -> str:
        values = _normalize(self._truncate(vector))
        table = self._table(len(values))
        cursor = self._db.execute(
            f'INSERT INTO "{table}" (owner_id, embedding) VALUES (?, ?)',
            (str(owner_id), _pack_f32(values)),
        )
        rowid = int(cursor.lastrowid or 0)
        self._ensure_spaces_table()
        if space:
            self._db.execute(
                f'INSERT OR REPLACE INTO "{self._SPACES_TABLE}" '
                "(dim, rowid, space) VALUES (?, ?, ?)",
                (len(values), rowid, space),
            )
        else:
            # Rowids can be reused after deletes; an untagged write
            # must not inherit a previous row's tag.
            self._db.execute(
                f'DELETE FROM "{self._SPACES_TABLE}" '
                "WHERE dim = ? AND rowid = ?",
                (len(values), rowid),
            )
        self.stats["puts"] += 1
        return str(rowid)

    def put_many(self, items: Sequence[tuple[Sequence[float], str]], *,
                 space: str = "") -> list[str]:
        # vec0 has no UPSERT and executemany() cannot report per-row rowids,
        # so batch by dimension and insert row-by-row: correct beats clever.
        return [self.put(vector, owner_id, space=space)
                for vector, owner_id in items]

    def delete(self, record_id: str) -> int:
        self._ensure_loaded()
        try:
            rowid = int(record_id)
        except (TypeError, ValueError):
            return 0
        total = 0
        for table, _ in self._tables():
            cursor = self._db.execute(f'DELETE FROM "{table}" WHERE rowid = ?', (rowid,))
            total += cursor.rowcount
        if self._db.table_exists(self._SPACES_TABLE):
            self._db.execute(
                f'DELETE FROM "{self._SPACES_TABLE}" WHERE rowid = ?',
                (rowid,))
        return total

    def delete_owner(self, owner_id: str) -> int:
        self._ensure_loaded()
        total = 0
        for table, dim in self._tables():
            if self._db.table_exists(self._SPACES_TABLE):
                self._db.execute(
                    f'DELETE FROM "{self._SPACES_TABLE}" WHERE dim = ? '
                    f'AND rowid IN (SELECT rowid FROM "{table}" '
                    "WHERE owner_id = ?)",
                    (dim, str(owner_id)),
                )
            cursor = self._db.execute(
                f'DELETE FROM "{table}" WHERE owner_id = ?', (str(owner_id),)
            )
            total += cursor.rowcount
        return total

    # ── reads ────────────────────────────────────────────────────────────
    def search(
        self, vector: Sequence[float], *, limit: int = 10,
        min_score: float = -1.0, space: str = ""
    ) -> list[VectorHit]:
        if limit <= 0:
            return []
        started = time.perf_counter()
        values = _normalize(self._truncate(vector))
        table = f"{self._TABLE_PREFIX}{len(values)}"
        self._ensure_loaded()
        if not self._db.table_exists(table):
            return []
        # Space filtering is post-scoring: fetch every row that can
        # pass the filter (matching space + legacy untagged) so
        # filtering cannot silently shrink the result set, without
        # giving up KNN for the common single-space store.
        fetch = limit
        if space:
            total = int(self._db.scalar(
                f'SELECT COUNT(*) FROM "{table}"', default=0))
            other = 0
            if self._db.table_exists(self._SPACES_TABLE):
                other = int(self._db.scalar(
                    f'SELECT COUNT(*) FROM "{self._SPACES_TABLE}" '
                    "WHERE dim = ? AND space != ?",
                    (len(values), space), default=0))
            fetch = max(limit, total - other)
        rows = self._db.query(
            f'SELECT rowid AS vid, owner_id, distance FROM "{table}" '
            "WHERE embedding MATCH ? AND k = ?",
            (_pack_f32(values), fetch),
        )
        spaces = self._space_of(len(values)) if space else {}
        hits: list[VectorHit] = []
        for row in rows:
            stored_space = spaces.get(int(row["vid"]), "")
            if not _space_matches(stored_space, space):
                continue
            score = max(-1.0, min(1.0, 1.0 - float(row["distance"])))
            if score < min_score:
                continue
            hits.append(
                VectorHit(
                    id=str(row["vid"]),
                    owner_type=self.owner_type,
                    owner_id=str(row["owner_id"]),
                    score=score,
                    model=stored_space or self.model,
                )
            )
            if len(hits) >= limit:
                break
        self.stats["searches"] += 1
        self.stats["search_seconds"] += time.perf_counter() - started
        return hits

    def count(self) -> int:
        self._ensure_loaded()
        total = 0
        for table, _ in self._tables():
            total += int(self._db.scalar(f'SELECT COUNT(*) FROM "{table}"', default=0))
        return total

    def stats_snapshot(self) -> dict[str, Any]:
        spaces: dict[str, int] = {}
        if self._db.table_exists(self._SPACES_TABLE):
            for row in self._db.query(
                    f'SELECT space, COUNT(*) AS n FROM "{self._SPACES_TABLE}" '
                    "GROUP BY space"):
                spaces[str(row["space"])] = int(row["n"])
        return {
            **self.stats,
            "backend": self.name,
            "tables": [name for name, _ in self._tables()],
            "truncate_dims": self.truncate_dims,
            "spaces": spaces,
        }


# ── usearch: HNSW for the large-memory end ────────────────────────────────────


def _probe_usearch() -> tuple[bool, str]:
    """Prove usearch actually works on this interpreter. Never raises."""
    if _usearch_index is None:
        return (False, "usearch is not installed")
    if _np is None:
        return (False, "usearch backend needs numpy")
    try:
        index = _usearch_index.Index(ndim=8, metric="ip", dtype="f32")
        vectors = _np.eye(8, dtype=_np.float32)[:2]
        index.add(_np.array([1, 2], dtype=_np.uint64), vectors)
        matches = index.search(vectors[:1], 2)
        keys = _np.atleast_2d(matches.keys)
        if keys.shape[1] == 0:
            return (False, "usearch probe search returned no matches")
        return (True, "usearch HNSW ready")
    except Exception as exc:  # noqa: BLE001 - probe must never raise; the reason is the product
        return (False, f"usearch probe failed: {exc}")


class USearchBackend(VectorBackend):
    """USearch HNSW index with a SQLite key→owner mapping table.

    Vectors live in the HNSW index (inner-product metric over L2-normalized
    vectors, which is cosine similarity); the ``memory_usearch_keys`` table
    maps the index's uint64 keys back to memory record ids, so the mapping
    survives restarts alongside the persisted index file. Approximate
    neighbours — exactness is what sqlite-vec is for.
    """

    name = "usearch"
    _KEYS_TABLE = "memory_usearch_keys"

    def __init__(
        self,
        db: Database,
        *,
        owner_type: str = "memory",
        model: str = "default",
        path: str | None = None,
        truncate_dims: int = 0,
    ) -> None:
        super().__init__(db, owner_type=owner_type, truncate_dims=truncate_dims)
        self.model = model
        if path is None and db.path is not None:
            path = str(db.path) + ".usearch"
        self._path = path
        self._indexes: dict[int, Any] = {}
        self._lock = threading.RLock()
        self.stats = {"puts": 0, "searches": 0, "search_seconds": 0.0}
        self._ensure_keys_table()

    @classmethod
    def available(cls) -> tuple[bool, str]:
        return _probe_usearch()

    @property
    def install_hint(self) -> str:
        return "pip install usearch"

    # ── index handling ───────────────────────────────────────────────────
    def _ensure_keys_table(self) -> None:
        self._db.execute(
            f'CREATE TABLE IF NOT EXISTS "{self._KEYS_TABLE}" ('
            "ukey INTEGER NOT NULL, dim INTEGER NOT NULL, "
            "owner_id TEXT NOT NULL, space TEXT NOT NULL DEFAULT '', "
            "PRIMARY KEY (ukey, dim))"
        )
        # Migrate pre-tagging databases: rows written before the space
        # column existed are legacy untagged (''), kept recallable.
        columns = {str(r["name"]) for r in self._db.query(
            f'PRAGMA table_info("{self._KEYS_TABLE}")')}
        if "space" not in columns:
            self._db.execute(
                f'ALTER TABLE "{self._KEYS_TABLE}" '
                "ADD COLUMN space TEXT NOT NULL DEFAULT ''")

    def _index_file(self, dim: int) -> str | None:
        return f"{self._path}.{dim}" if self._path else None

    def _index_for(self, dim: int) -> Any:
        """Return the HNSW index for ``dim``, building/loading it on demand."""
        with self._lock:
            index = self._indexes.get(dim)
            if index is None:
                index = _usearch_index.Index(ndim=dim, metric="ip", dtype="f32")
                fpath = self._index_file(dim)
                if fpath and os.path.exists(fpath):
                    index.load(fpath)
                self._indexes[dim] = index
            return index

    def _save(self, dim: int) -> None:
        fpath = self._index_file(dim)
        if fpath:
            index = self._indexes.get(dim)
            if index is not None:
                index.save(fpath)

    def _next_keys(self, dim: int, n: int) -> list[int]:
        start = int(
            self._db.scalar(
                f'SELECT COALESCE(MAX(ukey), 0) FROM "{self._KEYS_TABLE}" WHERE dim = ?',
                (dim,),
                default=0,
            )
        )
        return list(range(start + 1, start + 1 + n))

    # ── writes ───────────────────────────────────────────────────────────
    def put(self, vector: Sequence[float], owner_id: str, *,
            space: str = "") -> str:
        return self.put_many([(vector, owner_id)], space=space)[0]

    def put_many(self, items: Sequence[tuple[Sequence[float], str]], *,
                 space: str = "") -> list[str]:
        materialized = [(v, oid) for v, oid in items]
        if not materialized:
            return []
        ids: list[str] = []
        by_dim: dict[int, list[tuple[list[float], str]]] = {}
        for vector, owner_id in materialized:
            values = _normalize(self._truncate(vector))
            by_dim.setdefault(len(values), []).append((values, str(owner_id)))
        for dim, rows in by_dim.items():
            index = self._index_for(dim)
            keys = self._next_keys(dim, len(rows))
            matrix = _np.asarray([r[0] for r in rows], dtype=_np.float32)
            index.add(_np.asarray(keys, dtype=_np.uint64), matrix)
            self._db.executemany(
                f'INSERT INTO "{self._KEYS_TABLE}" '
                "(ukey, dim, owner_id, space) VALUES (?, ?, ?, ?)",
                [(key, dim, owner_id, space)
                 for key, (_, owner_id) in zip(keys, rows, strict=True)],
            )
            self._save(dim)
            ids.extend(str(key) for key in keys)
            self.stats["puts"] += len(rows)
        return ids

    def delete(self, record_id: str) -> int:
        try:
            ukey = int(record_id)
        except (TypeError, ValueError):
            return 0
        rows = self._db.query(
            f'SELECT dim FROM "{self._KEYS_TABLE}" WHERE ukey = ?', (ukey,)
        )
        total = 0
        for row in rows:
            dim = int(row["dim"])
            index = self._index_for(dim)
            index.remove(_np.asarray([ukey], dtype=_np.uint64))
            self._db.execute(
                f'DELETE FROM "{self._KEYS_TABLE}" WHERE ukey = ? AND dim = ?', (ukey, dim)
            )
            self._save(dim)
            total += 1
        return total

    def delete_owner(self, owner_id: str) -> int:
        rows = self._db.query(
            f'SELECT ukey, dim FROM "{self._KEYS_TABLE}" WHERE owner_id = ?', (str(owner_id),)
        )
        by_dim: dict[int, list[int]] = {}
        for row in rows:
            by_dim.setdefault(int(row["dim"]), []).append(int(row["ukey"]))
        total = 0
        for dim, keys in by_dim.items():
            index = self._index_for(dim)
            index.remove(_np.asarray(keys, dtype=_np.uint64))
            self._db.execute(
                f'DELETE FROM "{self._KEYS_TABLE}" WHERE dim = ? AND owner_id = ?',
                (dim, str(owner_id)),
            )
            self._save(dim)
            total += len(keys)
        return total

    # ── reads ────────────────────────────────────────────────────────────
    def search(
        self, vector: Sequence[float], *, limit: int = 10,
        min_score: float = -1.0, space: str = ""
    ) -> list[VectorHit]:
        if limit <= 0:
            return []
        started = time.perf_counter()
        values = _normalize(self._truncate(vector))
        dim = len(values)
        index = self._indexes.get(dim)
        if index is None:
            fpath = self._index_file(dim)
            if not (fpath and os.path.exists(fpath)):
                return []
            index = self._index_for(dim)
        size = len(index)
        if size == 0:
            return []
        query = _np.asarray([values], dtype=_np.float32)
        # Space filtering is post-scoring: fetch every key that can
        # pass the filter so it cannot silently shrink the result set.
        fetch = min(limit, size)
        if space:
            matching = int(self._db.scalar(
                f'SELECT COUNT(*) FROM "{self._KEYS_TABLE}" '
                "WHERE dim = ? AND (space = ? OR space = '')",
                (dim, space), default=0))
            fetch = min(size, max(limit, matching))
        matches = index.search(query, fetch)
        # usearch squeezes the batch dimension for a single query vector
        keys = [int(k) for k in _np.atleast_2d(matches.keys)[0].tolist()]
        distances = [float(d) for d in _np.atleast_2d(matches.distances)[0].tolist()]
        placeholders = ", ".join("?" for _ in keys)
        rows = self._db.query(
            f'SELECT ukey, owner_id, space FROM "{self._KEYS_TABLE}" '
            f"WHERE dim = ? AND ukey IN ({placeholders})",
            [dim, *keys],
        )
        owners = {int(r["ukey"]): str(r["owner_id"]) for r in rows}
        spaces = {int(r["ukey"]): str(r["space"] or "") for r in rows}
        hits: list[VectorHit] = []
        for key, distance in zip(keys, distances, strict=True):
            if not _space_matches(spaces.get(key, ""), space):
                continue
            # inner-product distance on normalized vectors is 1 - cosine
            score = max(-1.0, min(1.0, 1.0 - distance))
            if score < min_score:
                continue
            hits.append(
                VectorHit(
                    id=str(key),
                    owner_type=self.owner_type,
                    owner_id=owners.get(key, ""),
                    score=score,
                    model=spaces.get(key) or self.model,
                )
            )
            if len(hits) >= limit:
                break
        self.stats["searches"] += 1
        self.stats["search_seconds"] += time.perf_counter() - started
        return hits

    def count(self) -> int:
        return int(self._db.scalar(f'SELECT COUNT(*) FROM "{self._KEYS_TABLE}"', default=0))

    def stats_snapshot(self) -> dict[str, Any]:
        spaces: dict[str, int] = {}
        for row in self._db.query(
                f'SELECT space, COUNT(*) AS n FROM "{self._KEYS_TABLE}" '
                "GROUP BY space"):
            spaces[str(row["space"] or "")] = int(row["n"])
        return {
            **self.stats,
            "backend": self.name,
            "dims": sorted(self._indexes),
            "path": self._path,
            "spaces": spaces,
        }


# ── wisdom corpus index, as a backend ────────────────────────────────────────


class WisdomVectorBackend(VectorBackend):
    """The wisdom corpus :class:`VectorIndex` under the backend contract.

    Wave 16 convergence: wisdom's index was a third vector truth with
    its own implicit space discipline (backend+dim pin). It is now a
    backend like the others — same ``put``/``search``/``delete``/
    ``count`` contract, same embedder-space tags
    (:mod:`nomorals.memory.spaces`). The index is *single-space* by
    construction, so the contract takes its pinned form: a write
    tagged with a different space is refused fast
    (:class:`SpaceMismatchError`, naming both spaces), an untagged
    write adopts the pinned space, and a search tagged with a
    different space has no comparable vectors and returns ``[]``
    rather than cross-space garbage. Capability is untouched — the
    corpus index keeps its vec0/python tiers, tradition filters and
    embedding cache; only the duplicate truth was removed.
    """

    name = "wisdom"

    def __init__(self, index: Any, *, owner_type: str = "memory",
                 truncate_dims: int = 0) -> None:
        # No Database handle: the index owns its own SQLite file.
        super().__init__(None, owner_type=owner_type,  # type: ignore[arg-type]
                         truncate_dims=truncate_dims)
        self._index = index

    @classmethod
    def available(cls) -> tuple[bool, str]:
        return (True, "built in — pure-Python tier always available")

    @property
    def space(self) -> str:
        """The one embedder space this backend serves."""
        return normalize_space(getattr(self._index, "space", "")) or \
            f"wisdom:{getattr(self._index, 'backend_name', '')}:" \
            f"{getattr(self._index, 'dim', '')}"

    def _key(self, owner_id: str) -> str:
        return f"{self.owner_type}:{owner_id}"

    def put(self, vector: Sequence[float], owner_id: str, *,
            space: str = "") -> str:
        assert_space_compatible(self.space, space,
                                context="wisdom vector backend")
        key = self._key(str(owner_id))
        self._index.upsert(key, list(self._truncate(vector)))
        return key

    def delete(self, record_id: str) -> int:
        delete = getattr(self._index, "delete", None)
        if delete is None:  # pre-convergence index shape
            return 0
        return int(delete(str(record_id)))

    def delete_owner(self, owner_id: str) -> int:
        return self.delete(self._key(str(owner_id)))

    def search(
        self, vector: Sequence[float], *, limit: int = 10,
        min_score: float = -1.0, space: str = ""
    ) -> list[VectorHit]:
        if space and not is_untagged(space) \
                and normalize_space(space) != self.space:
            return []  # no comparable vectors in this space
        prefix = f"{self.owner_type}:"
        hits = self._index.search(
            list(self._truncate(vector)), top=max(limit, 0),
            min_score=min_score if min_score > 0 else 0.0)
        out: list[VectorHit] = []
        for key, score in hits:
            if not str(key).startswith(prefix):
                continue  # another owner's vectors share the index
            if score < min_score:
                continue
            out.append(VectorHit(
                id=str(key), owner_type=self.owner_type,
                owner_id=str(key)[len(prefix):], score=float(score),
                model=self.space))
        return out[:limit]

    def count(self) -> int:
        return int(self._index.count())

    def stats_snapshot(self) -> dict[str, Any]:
        stats = {}
        index_stats = getattr(self._index, "stats", None)
        if callable(index_stats):
            try:
                stats = dict(index_stats())
            except Exception:  # noqa: BLE001 — stats never break recall
                stats = {}
        return {"backend": self.name, "space": self.space, **stats}


#: The storage VectorStore's backend name in the converged surface.
#: ``LegacyStoreBackend`` remains the historical name; both construct
#: the same adapter — alias, never a second implementation.
StorageVectorBackend = LegacyStoreBackend


def adapt_vector_backend(store: Any, *, db: Database | None = None,
                         owner_type: str = "memory") -> VectorBackend:
    """Bring any system vector store under the one backend contract.

    Dispatch: a :class:`VectorBackend` passes through unchanged;
    ``storage.vectors.VectorStore`` becomes :class:`LegacyStoreBackend`;
    ``wisdom.vectorstore.VectorIndex`` (duck-typed, so this module
    never imports wisdom at module level) becomes
    :class:`WisdomVectorBackend`. Anything else raises with the menu —
    a store that cannot honour the space-tag contract must not sneak
    into recall as a parallel truth.
    """
    if isinstance(store, VectorBackend):
        return store
    if isinstance(store, VectorStore):
        return LegacyStoreBackend(db or store.db, owner_type=owner_type,
                                  vectors=store)
    if all(hasattr(store, attr) for attr in
           ("upsert", "search", "count", "backend_name", "dim")):
        return WisdomVectorBackend(store, owner_type=owner_type)
    raise TypeError(
        f"cannot adapt {type(store).__name__} as a vector backend; "
        "expected a VectorBackend, storage.vectors.VectorStore, or "
        "wisdom.vectorstore.VectorIndex — every store serving recall "
        "must honour the embedder-space contract "
        "(nomorals.memory.spaces)")


# ── selection ────────────────────────────────────────────────────────────────

BACKEND_NAMES = ("sqlite-vec", "usearch", "legacy")

_BUILDERS: dict[str, type[VectorBackend]] = {
    "sqlite-vec": SqliteVecBackend,
    "usearch": USearchBackend,
    "legacy": LegacyStoreBackend,
}

_INSTALL_HINTS = {
    "sqlite-vec": "pip install sqlite-vec",
    "usearch": "pip install usearch",
    "legacy": "",
}


def available_backends() -> list[dict[str, Any]]:
    """Every known backend with its availability and install hint."""
    report = []
    for name in BACKEND_NAMES:
        ok, reason = _BUILDERS[name].available()
        report.append(
            {
                "name": name,
                "available": ok,
                "reason": reason,
                "install": _INSTALL_HINTS[name],
            }
        )
    return report


def select_vector_backend(
    db: Database,
    *,
    preference: str | None = None,
    owner_type: str = "memory",
    vectors: VectorStore | None = None,
    index_path: str | None = None,
) -> VectorBackend:
    """Pick a vector backend.

    Backend options (all user-configurable via ``preference``):
    ``"auto"`` (the default) — first available in quality order
    sqlite-vec → usearch → legacy; ``"sqlite-vec"`` — the primary,
    ``vec0`` tables inside the existing database file; ``"usearch"``
    — HNSW sidecar index for the large-memory end;
    ``"legacy"`` — the built-in :class:`VectorStore` (deprecated as
    the default path — it full-loads the table on first search — kept
    as the always-available fallback and the parity referee).

    ``preference="auto"`` (the default) takes the first available backend in
    quality order: sqlite-vec → usearch → legacy. A named preference that is
    not installed raises :class:`RuntimeError` with the install command —
    fail fast, never silently downgrade.
    """
    pref = (preference or "auto").strip().lower()
    if pref == "auto":
        for name in BACKEND_NAMES:
            ok, _ = _BUILDERS[name].available()
            if ok:
                backend = _build(name, db, owner_type=owner_type, vectors=vectors, index_path=index_path)
                _log.debug("vector backend selected: %s", name)
                return backend
        raise StorageError("no vector backend available — not even the built-in legacy store")
    if pref not in _BUILDERS:
        raise ValueError(
            f"unknown vector backend {preference!r}; choose from 'auto', "
            + ", ".join(repr(n) for n in BACKEND_NAMES)
        )
    ok, reason = _BUILDERS[pref].available()
    if not ok:
        hint = _INSTALL_HINTS[pref]
        raise RuntimeError(
            f"vector backend {pref!r} is not available: {reason}. Install it with: {hint}"
        )
    return _build(pref, db, owner_type=owner_type, vectors=vectors, index_path=index_path)


def _build(
    name: str,
    db: Database,
    *,
    owner_type: str,
    vectors: VectorStore | None,
    index_path: str | None,
) -> VectorBackend:
    if name == "legacy":
        return LegacyStoreBackend(db, owner_type=owner_type, vectors=vectors)
    if name == "usearch":
        return USearchBackend(db, owner_type=owner_type, path=index_path)
    return SqliteVecBackend(db, owner_type=owner_type)
