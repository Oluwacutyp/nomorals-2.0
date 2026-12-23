"""Durable retrieval index — the department's persistent corpus store.

The spine (:mod:`nomorals.retrieval.spine`) searches corpora the
caller supplies; this organ is the corpus that *lives* somewhere:
documents upserted once, searched forever, surviving restarts.

Corporation-grade state discipline, same family as the careers /
finance stores:

* **Schema + migration** — ``{"version": 1, "documents": {...}}``;
  a v0 bare ``{id: doc}`` mapping (or list of docs) migrates on load.
* **Atomic durable saves** — unique tmp file + fsync + replace +
  directory fsync; a ``.bak`` copy of the last good state rides
  beside it (owner may disable with ``NM_RETRIEVAL_INDEX_BACKUP=0``).
* **Recovery** — unreadable main bytes are quarantined by the
  storeguard family guard; if the backup parses, the index restores
  from it and says so (``recovered_from_backup``), never silently
  empty.  With no valid backup, saves refuse rather than overwrite
  the quarantined bytes.
* **Concurrency** — one lock per path (shared across instances in
  this process) around every load-modify-save, so parallel lanes
  upserting at once lose nothing and never collide on the tmp file.
* **Parallel lanes** — ``upsert_many`` validates/prepares documents
  on parallel lanes then commits once; ``batch_search`` runs queries
  on lanes with per-query error isolation, order preserved, owner
  lane = the caller's own thread for single searches.
* **Learning** — outcomes record into the shared department-learning
  contract under true labels (success / ``errored``), fail-open.

Owner sovereignty: no size cap, no document filtering; the path is
owner-overridable (``NM_RETRIEVAL_INDEX``), retention is the owner's.
"""

from __future__ import annotations

import json
import math
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Iterable, Sequence

from ..core.logging_setup import get_logger
from ..core.storeguard import StoreUnreadableError, read_json_file

_log = get_logger("nomorals.retrieval.index")

__all__ = ["RetrievalIndex", "IndexError_", "index_path", "SCHEMA_VERSION"]

SCHEMA_VERSION = 1

_locks: dict[str, threading.RLock] = {}
_locks_guard = threading.Lock()


def _path_lock(path: Path) -> threading.RLock:
    key = str(path.resolve()) if path.parent.exists() else str(path)
    with _locks_guard:
        return _locks.setdefault(key, threading.RLock())


class IndexError_(ValueError):
    """An index operation refused in words (bad document, bad query)."""


def index_path(settings: Any = None) -> Path:
    """Index store path: owner env override > settings home > NM_HOME."""
    raw = (os.environ.get("NM_RETRIEVAL_INDEX") or "").strip()
    if raw:
        return Path(raw).expanduser()
    if settings is not None:
        home = getattr(settings, "home_path", None) or getattr(
            settings, "home", None)
        if home:
            return Path(home) / "retrieval" / "index.json"
    home = (os.environ.get("NM_HOME") or "").strip() or "~/.nomorals"
    return Path(home).expanduser() / "retrieval" / "index.json"


def _atomic_write(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:12]}.tmp")
    try:
        with tmp.open("w", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, indent=1, ensure_ascii=False))
            fh.flush()
            os.fsync(fh.fileno())
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
    try:  # directory fsync: the rename itself is durable
        fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        pass


def _backup_enabled() -> bool:
    return (os.environ.get("NM_RETRIEVAL_INDEX_BACKUP") or "1").strip() \
        not in ("0", "false", "no")


class RetrievalIndex:
    """Persistent document index searched through the one spine."""

    def __init__(self, path: str | Path | None = None, *,
                 spine: Any = None) -> None:
        self.path = Path(path) if path is not None else index_path()
        self._spine = spine  # lazy RetrievalSpine
        self._lock = _path_lock(self.path)
        self._unreadable: BaseException | None = None
        self.recovered_from_backup = False
        self.migrated_from: int | None = None
        # Prepared-corpus cache (tokenized + IDF), keyed by the
        # store file's stat: repeated searches never re-tokenize
        # the whole corpus; any write invalidates by stat change.
        self._corpus_cache: tuple[Any, Any] | None = None

    # ── spine ────────────────────────────────────────────────────
    @property
    def spine(self) -> Any:
        if self._spine is None:
            from .spine import RetrievalSpine

            self._spine = RetrievalSpine()
        return self._spine

    # ── persistence ──────────────────────────────────────────────
    def _backup_path(self) -> Path:
        return self.path.with_suffix(self.path.suffix + ".bak")

    @staticmethod
    def _coerce_docs(data: Any) -> tuple[dict[str, dict[str, Any]], int]:
        """(documents, schema_version) from any historic shape."""
        if isinstance(data, dict) and isinstance(
                data.get("documents"), dict):
            return ({str(k): dict(v) for k, v in
                     data["documents"].items() if isinstance(v, dict)},
                    int(data.get("version") or SCHEMA_VERSION))
        if isinstance(data, dict):  # v0: bare {id: doc}
            return ({str(k): dict(v) for k, v in data.items()
                     if isinstance(v, dict)}, 0)
        if isinstance(data, list):  # v0: list of docs
            docs = {}
            for row in data:
                if isinstance(row, dict) and row.get("id"):
                    docs[str(row["id"])] = dict(row)
            return docs, 0
        return {}, SCHEMA_VERSION

    def _load(self) -> dict[str, dict[str, Any]]:
        data, exc = read_json_file(
            self.path, site="retrieval.index._load", logger=_log)
        if exc is not None:
            # Recovery: a valid backup restores service; the corrupt
            # bytes stay quarantined for forensics.
            bak_data, bak_exc = read_json_file(
                self._backup_path(), site="retrieval.index._load.bak",
                logger=_log)
            if bak_exc is None and bak_data is not None:
                docs, _ = self._coerce_docs(bak_data)
                self._unreadable = None
                self.recovered_from_backup = True
                _log.warning(
                    "retrieval index %s unreadable (%s); recovered "
                    "%d documents from backup", self.path, exc, len(docs))
                try:
                    _atomic_write(self.path, {
                        "version": SCHEMA_VERSION, "documents": docs})
                except OSError:
                    pass
                return docs
            self._unreadable = exc
            return {}
        if data is not None:
            self._unreadable = None
            docs, version = self._coerce_docs(data)
            if version < SCHEMA_VERSION:
                self.migrated_from = version
            return docs
        return {}

    def _save(self, docs: dict[str, dict[str, Any]]) -> None:
        if self._unreadable is not None:
            raise StoreUnreadableError(
                f"retrieval index {self.path} is unreadable "
                f"({self._unreadable}); original bytes quarantined — "
                "refusing to overwrite them")
        payload = {"version": SCHEMA_VERSION, "documents": docs}
        _atomic_write(self.path, payload)
        if _backup_enabled():
            try:
                _atomic_write(self._backup_path(), payload)
            except OSError as exc:  # backup is insurance, not the save
                _log.warning("retrieval index backup failed: %s", exc)

    # ── learning (true labels, fail-open) ────────────────────────
    def _record(self, action: str, success: bool, detail: str = "",
                latency_ms: float | None = None) -> None:
        try:
            from .department import record_outcome

            record_outcome(action, success, detail=detail,
                           latency_ms=latency_ms,
                           status=None if success else "errored")
        except Exception:  # noqa: BLE001 — learning never breaks work
            pass

    # ── CRUD ─────────────────────────────────────────────────────
    @staticmethod
    def _prepare(doc: Any) -> dict[str, Any]:
        if not isinstance(doc, dict):
            raise IndexError_(f"document must be a mapping, got "
                              f"{type(doc).__name__}")
        doc_id = str(doc.get("id") or "").strip()
        text = str(doc.get("text") or "")
        if not doc_id:
            raise IndexError_("document needs an id")
        if not text.strip():
            raise IndexError_(f"document {doc_id!r} needs text")
        out = dict(doc)
        out["id"] = doc_id
        out["text"] = text
        out.setdefault("indexed_at", time.time())
        return out

    def upsert(self, doc: dict[str, Any]) -> dict[str, Any]:
        prepared = self._prepare(doc)
        with self._lock:
            docs = self._load()
            docs[prepared["id"]] = prepared
            self._save(docs)
        self._record("index_upsert", True, detail=prepared["id"])
        return dict(prepared)

    def upsert_many(self, docs: Iterable[dict[str, Any]], *,
                    workers: int | None = None,
                    chunk: bool = False,
                    chunk_chars: int = 1200,
                    chunk_overlap: int = 150) -> dict[str, Any]:
        """Parallel prepare, single atomic commit, per-item isolation.

        With ``chunk=True`` each document first passes the ingestion
        chunking specialist (structure-aware passages with parent
        provenance, ``<id>#<n>``) so long documents are retrievable
        by passage, not one diluted whole; a document that cannot
        chunk is isolated into ``errors`` like any bad row.  Default
        off: existing corpora keep their exact ids.
        """
        seq = list(docs)
        chunk_errors: list[dict[str, Any]] = []
        if chunk:
            from .chunking import chunk_documents

            expanded = chunk_documents(
                seq, max_chars=chunk_chars,
                overlap_chars=chunk_overlap, workers=workers)
            seq = expanded["documents"]
            chunk_errors = expanded["errors"]
        from .department import parallel_map

        prepared = parallel_map(
            lambda d: self._prepare(d), seq, workers=workers,
            capture_errors=True)
        ok_docs = [d for d in prepared
                   if isinstance(d, dict) and d.get("id")]
        errors = [{"index": i, "error": d.get("error", "")}
                  for i, d in enumerate(prepared)
                  if not (isinstance(d, dict) and d.get("id"))]
        if ok_docs:
            with self._lock:
                current = self._load()
                for doc in ok_docs:
                    current[doc["id"]] = doc
                self._save(current)
        errors = chunk_errors + errors
        self._record("index_upsert_many", not errors,
                     detail=f"{len(ok_docs)}/{len(seq)} upserted")
        return {"ok": not errors, "upserted": len(ok_docs),
                "errors": errors, "total": len(seq),
                "chunked": bool(chunk)}

    def get(self, doc_id: str) -> dict[str, Any] | None:
        with self._lock:
            doc = self._load().get(str(doc_id))
        return dict(doc) if doc else None

    def remove(self, doc_id: str) -> bool:
        with self._lock:
            docs = self._load()
            if str(doc_id) not in docs:
                return False
            del docs[str(doc_id)]
            self._save(docs)
        self._record("index_remove", True, detail=str(doc_id))
        return True

    def list(self, *, limit: int = 0) -> list[dict[str, Any]]:
        """All documents, id order. ``limit <= 0`` = all (unlimited)."""
        with self._lock:
            docs = [dict(d) for _, d in sorted(self._load().items())]
        return docs if limit <= 0 else docs[:limit]

    def clear(self) -> int:
        with self._lock:
            n = len(self._load())
            self._save({})
        self._record("index_clear", True, detail=f"{n} removed")
        return n

    # ── search ───────────────────────────────────────────────────
    def _corpus(self) -> Any:
        from .spine import _DocCorpus

        try:
            stat = self.path.stat()
            key = (stat.st_mtime_ns, stat.st_size)
        except OSError:
            key = None
        if self._corpus_cache is not None \
                and self._corpus_cache[0] == key and key is not None:
            return self._corpus_cache[1]
        corpus = _DocCorpus(self.list(), name="index")
        self._corpus_cache = (key, corpus)
        return corpus

    def search(self, query: str, *, top: int = 5, mode: str = "hybrid",
               min_score: float | None = None,
               diversify: bool = False) -> list[dict[str, Any]]:
        started = time.perf_counter()
        try:
            hits = self.spine.search(
                query, self._corpus(), top=top, mode=mode,
                min_score=min_score, diversify=diversify)
        except Exception as exc:
            self._record("index_search", False,
                         detail=f"{type(exc).__name__}: {exc}")
            raise
        self._record("index_search", True,
                     detail=f"hits={len(hits)} mode={mode}",
                     latency_ms=(time.perf_counter() - started) * 1000)
        return [h.to_dict() for h in hits]

    def batch_search(self, queries: Sequence[str], *, top: int = 5,
                     mode: str = "hybrid",
                     workers: int | None = None) -> list[dict[str, Any]]:
        """Queries on parallel lanes; one bad query never sinks the
        batch; result order is input order (per-key ordering)."""
        from .department import parallel_map

        corpus = self._corpus()

        def one(query: str) -> dict[str, Any]:
            hits = self.spine.search(query, corpus, top=top, mode=mode)
            return {"query": query, "ok": True,
                    "hits": [h.to_dict() for h in hits]}

        results = parallel_map(one, list(queries), workers=workers,
                               capture_errors=True)
        out: list[dict[str, Any]] = []
        for query, result in zip(queries, results):
            if isinstance(result, dict) and result.get("ok"):
                out.append(result)
            else:
                out.append({"query": query, "ok": False, "hits": [],
                            "error": (result or {}).get("error", "?")})
        failures = sum(1 for r in out if not r["ok"])
        self._record("index_batch_search", failures == 0,
                     detail=f"{len(out) - failures}/{len(out)} queries")
        return out

    # ── evaluation ───────────────────────────────────────────────
    def evaluate(self, qrels: dict[str, Sequence[str]], *, k: int = 5,
                 mode: str = "hybrid",
                 workers: int | None = None) -> dict[str, Any]:
        """Recall@k / MRR / nDCG@k against relevance judgments.

        ``qrels`` maps query -> relevant doc ids (binary relevance).
        Queries with no relevant docs are reported, not scored as 0.
        """
        if k <= 0:
            raise IndexError_("evaluate k must be >= 1")
        queries = list(qrels)
        results = self.batch_search(queries, top=k, mode=mode,
                                    workers=workers)
        per_query: list[dict[str, Any]] = []
        recalls, rrs, ndcgs = [], [], []
        for query, result in zip(queries, results):
            relevant = [str(r) for r in qrels[query]]
            rel_set = set(relevant)
            ranked = [str(h.get("provenance", {}).get("doc_id")
                          or h["key"]) for h in result["hits"]]
            if not rel_set:
                per_query.append({"query": query, "scored": False,
                                  "reason": "no relevant docs judged"})
                continue
            hits_at_k = [1 if key in rel_set else 0 for key in ranked[:k]]
            recall = sum(hits_at_k) / len(rel_set)
            rr = next((1.0 / (i + 1) for i, h in enumerate(hits_at_k)
                       if h), 0.0)
            dcg = sum(h / math.log2(i + 2)
                      for i, h in enumerate(hits_at_k))
            ideal = sum(1.0 / math.log2(i + 2)
                        for i in range(min(k, len(rel_set))))
            ndcg = dcg / ideal if ideal else 0.0
            recalls.append(recall)
            rrs.append(rr)
            ndcgs.append(ndcg)
            per_query.append({
                "query": query, "scored": True, "ranked": ranked,
                "recall_at_k": round(recall, 4),
                "reciprocal_rank": round(rr, 4),
                "ndcg_at_k": round(ndcg, 4)})
        n = len(recalls)
        report = {
            "ok": True, "k": k, "mode": mode, "queries": len(queries),
            "scored_queries": n,
            "recall_at_k": round(sum(recalls) / n, 4) if n else None,
            "mrr": round(sum(rrs) / n, 4) if n else None,
            "ndcg_at_k": round(sum(ndcgs) / n, 4) if n else None,
            "per_query": per_query,
        }
        self._record("index_evaluate", True,
                     detail=f"recall@{k}={report['recall_at_k']}")
        return report

    # ── stats / doctor / export-import ───────────────────────────
    def stats(self) -> dict[str, Any]:
        with self._lock:
            docs = self._load()
            unreadable = self._unreadable
        from .spine import tokenize

        total_tokens = sum(len(tokenize(d.get("text", "")))
                           for d in docs.values())
        return {
            "path": str(self.path), "schema_version": SCHEMA_VERSION,
            "documents": len(docs), "total_tokens": total_tokens,
            "avg_tokens": (round(total_tokens / len(docs), 2)
                           if docs else 0.0),
            "backup_exists": self._backup_path().exists(),
            "recovered_from_backup": self.recovered_from_backup,
            "migrated_from": self.migrated_from,
            "unreadable": (str(unreadable) if unreadable else None),
            "cache": self.spine.cache_stats(),
        }

    def doctor(self) -> dict[str, Any]:
        """Health + repair report: state named honestly, backup
        recovery attempted on load, nothing invented."""
        stats = self.stats()
        ok = stats["unreadable"] is None
        return {"ok": ok, "department": "retrieval", "index": stats,
                "repair": ("recovered from backup"
                           if self.recovered_from_backup else
                           "none needed" if ok else
                           "main + backup unreadable; bytes quarantined, "
                           "saves refuse until owner restores")}

    def export(self) -> dict[str, Any]:
        return {"version": SCHEMA_VERSION, "documents": self.list(),
                "exported_at": time.time()}

    def import_(self, payload: Any, *, replace: bool = False,
                workers: int | None = None) -> dict[str, Any]:
        if isinstance(payload, dict):
            rows = payload.get("documents")
            if isinstance(rows, dict):
                rows = list(rows.values())
        elif isinstance(payload, list):
            rows = payload
        else:
            rows = None
        if not isinstance(rows, list):
            raise IndexError_("import payload needs a documents list")
        if replace:
            self.clear()
        return self.upsert_many(rows, workers=workers)
