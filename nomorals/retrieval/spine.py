"""One retrieval spine (L3): embed → index → fuse → rerank.

Finding 2 fix. Before this, retrieval lived in six files with per-organ
variants (storage/vectors, memory/vector_backends, memory/embeddings,
wisdom/embeddings, wisdom/vectorstore, books/library FTS5, two RRF
fusers) and Wisdom never imported the storage or memory mechanisms.

This module is the single spine. Organs supply *corpora* (a list of docs,
a books.Library, a CanonCorpus, anything with a ``search`` method) —
never mechanisms. Embedding backends are resolved lazily with a
deterministic hash fallback, so the spine works with zero optional
dependencies and upgrades to a real model backend when one is present.

Pipeline::

    embed  →  keyword (BM25-lite / FTS) + semantic (cosine KNN)
           →  RRF fuse (with per-source weights + evidence transparency)
           →  MMR rerank (relevance vs novelty) + similarity floor

Every hit carries ``scores`` (per-source scores + fused score) and
``provenance`` (where the passage came from), so callers can cite, not
just rank.
"""

from __future__ import annotations

import hashlib
import math
from functools import lru_cache
from operator import mul as _mul
import os
import re
import threading
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Sequence

__all__ = [
    "Hit", "HashEmbedder", "RetrievalSpine",
    "rrf_fuse", "mmr_rerank", "cosine_sim", "tokenize",
    "adapt_library", "adapt_corpus",
]

def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        return default


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


#: Config knobs (all user-configurable; 0 = unlimited where a cap):
#: NM_RETRIEVAL_OVERFETCH candidate multiplier per lane (default 3, 0=all),
#: NM_RETRIEVAL_MIN_SCORE semantic relevance floor (default 0.05),
#: NM_RETRIEVAL_EMBED_CACHE embed-cache entries (default 0 = unlimited),
#: NM_RETRIEVAL_MMR_LAMBDA, NM_RETRIEVAL_RRF_K, NM_RETRIEVAL_BM25_K1/_B,
#: NM_RETRIEVAL_HASH_DIM.
def _overfetch(top: int) -> int:
    if top <= 0:
        return 1_000_000  # unlimited: fetch every candidate
    mult = _env_int("NM_RETRIEVAL_OVERFETCH", 3)
    if mult <= 0:
        return max(top, 1_000_000)
    return max(top, top * mult)


def _min_score_default() -> float:
    return _env_float("NM_RETRIEVAL_MIN_SCORE", 0.05)


# Unicode word tokens (letters/digits in any script, internal
# apostrophes kept): a universal spine must not silently drop
# accented / CJK / Cyrillic corpora on the floor.  Underscore is a
# separator, as before.
_TOKEN = re.compile(r"[^\W_]+(?:'[^\W_]+)?", re.UNICODE)
_STOP = frozenset(
    "the a an and or of to in on at for with is was were be been are "
    "had has have it its they them he she his her we you your this that "
    "as by from".split()
)

#: Suffix-strip stemmer — copied from ``nomorals.memory.embeddings._stem``
#: (the canonical source). Retrieval is layer 0 and memory is layer 3,
#: so the spine must NOT import memory; the copy keeps tokenization
#: identical across the two hashing embedders (spine ``HashEmbedder``
#: vs memory ``Embedder``'s hashing fallback) so their rankings agree.
#: Keep in sync with ``memory/embeddings.py`` when either changes.
_SUFFIXES = (
    "ational", "iveness", "fulness", "ousness", "ization", "isation",
    "ements", "ement", "ations", "ation", "ically", "ingly", "edly",
    "ings", "ing", "ness", "ment", "able", "ible", "ally", "ence",
    "ance", "ies", "ers", "est", "ed", "es", "ly", "er", "s",
)


@lru_cache(maxsize=131072)
def _stem(token: str) -> str:
    """Strip common English suffixes so morphological variants collide.

    Iterative on purpose: "preferred" -> "preferr" -> "pref" has to land
    on the same feature as "prefers" -> "pref". Deliberately crude —
    a full Porter stemmer is not worth the dependency, and
    over-stemming is harmless in a bag-of-features hash because the
    bigram features still carry word order.
    """
    if len(token) <= 3:
        return token
    for _ in range(3):
        stripped = token
        for suffix in _SUFFIXES:
            if stripped.endswith(suffix) and len(stripped) - len(suffix) >= 3:
                stripped = stripped[: -len(suffix)]
                if suffix in ("ed", "ing", "ingly", "edly"):
                    stripped = _undouble(stripped)
                break
        if stripped == token:
            break
        token = stripped
    return token


_DO_NOT_UNDOUBLE = frozenset({"ll", "ss", "zz"})


def _undouble(word: str) -> str:
    """Undo consonant doubling after dropping -ed/-ing.

    "preferred" -> "preferr" is wrong; Porter undoubles it to "prefer"
    so it lands on the same feature as "prefers". ll/ss/zz are real
    endings, not doubling, so they are left alone.
    """
    if len(word) >= 3 and word[-1] == word[-2] and word[-1].isalpha() and word[-1] not in "aeiou":
        if word[-2:] not in _DO_NOT_UNDOUBLE:
            return word[:-1]
    return word


def tokenize(text: str) -> list[str]:
    """Casefolded word tokens, stopwords removed, suffix-stemmed.

    ASCII tokens stem exactly as ``nomorals.memory.embeddings`` so
    the spine's keyword lane and memory's hashing embedder agree on
    English; non-ASCII tokens pass through unstemmed (the English
    suffix rules would mangle them) instead of being dropped.
    """
    out: list[str] = []
    for tok in _TOKEN.findall((text or "").casefold()):
        if tok in _STOP:
            continue
        out.append(_stem(tok) if tok.isascii() else tok)
    return out


def cosine_sim(a: Sequence[float], b: Sequence[float]) -> float:
    """Cosine similarity; 0.0 on empty / zero vectors (never NaN)."""
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(map(_mul, a, b))
    na = math.sqrt(sum(map(_mul, a, a)))
    nb = math.sqrt(sum(map(_mul, b, b)))
    if na == 0.0 or nb == 0.0 or not math.isfinite(dot + na + nb):
        return 0.0
    return max(-1.0, min(1.0, dot / (na * nb)))


@dataclass
class Hit:
    """One fused, ranked result with full score transparency."""

    key: str
    text: str
    score: float = 0.0
    source: str = ""  # "keyword" | "semantic" | "fused"
    scores: dict[str, float] = field(default_factory=dict)
    provenance: dict[str, Any] = field(default_factory=dict)
    rank: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key, "text": self.text,
            "score": round(self.score, 4), "source": self.source,
            "scores": {k: round(v, 4) for k, v in self.scores.items()},
            "provenance": self.provenance, "rank": self.rank,
        }


def rrf_fuse(rankings: list[list[str]], *, k: int = 60,
             weights: list[float] | None = None) -> dict[str, float]:
    """Reciprocal-rank fusion. ``rankings`` = per-source ordered key lists.

    Score(key) = Σ_source weight_source / (k + rank_source(key)).
    Keys absent from a source contribute 0 from that source.
    """
    if k < 0 or not math.isfinite(k):
        raise ValueError(f"rrf k must be finite and >= 0, got {k!r}")
    if weights is not None and len(weights) != len(rankings):
        raise ValueError(
            f"weights ({len(weights)}) must match rankings "
            f"({len(rankings)}); refusing to silently drop a source")
    w = list(weights) if weights is not None else [1.0] * len(rankings)
    fused: dict[str, float] = {}
    for ranking, weight in zip(rankings, w):
        if not math.isfinite(weight):
            raise ValueError(f"rrf weight must be finite, got {weight!r}")
        seen: set[str] = set()
        for rank, key in enumerate(ranking):
            if key in seen:
                continue  # one source, one vote: best rank only
            seen.add(key)
            fused[key] = fused.get(key, 0.0) + weight / (k + rank + 1)
    return fused


def mmr_rerank(items: list[Hit], *, top: int = 5,
               lambda_: float = 0.6) -> list[Hit]:
    """Maximal-marginal-relevance selection over already-scored hits.

    Picks ``lambda_ * relevance - (1 - lambda_) * max_sim_to_selected``
    with token-Jaccard similarity, so near-duplicates stop crowding out
    coverage. Deterministic: ties break by original score, then key.
    ``top <= 0`` means all items (owner-unlimited convention).
    Duplicate keys are distinct hits (identity, not key, is tracked).
    """
    if not items:
        return []
    if not 0.0 <= lambda_ <= 1.0:
        raise ValueError(f"lambda_ must be in [0, 1], got {lambda_!r}")
    limit = len(items) if top <= 0 else min(top, len(items))
    token_sets = [set(tokenize(h.text)) for h in items]

    def _jaccard(a: set[str], b: set[str]) -> float:
        if not a or not b:
            return 0.0
        return len(a & b) / len(a | b)

    # Normalize relevance into [0, 1] so the diversity term (Jaccard,
    # also [0, 1]) is comparable whatever scale the caller scored in
    # (fused RRF ~0.03, keyword TF-IDF <<1, cosine ~1). Without this,
    # diversity swamps relevance on fused results.
    _max = max((h.score for h in items), default=0.0)
    _rel = [(h.score / _max if _max > 0 else 0.0) for h in items]
    remaining = sorted(range(len(items)),
                       key=lambda i: (-items[i].score, items[i].key, i))
    selected: list[int] = [remaining.pop(0)]
    while remaining and len(selected) < limit:
        best_i: int | None = None
        best_val = float("-inf")
        for i in remaining:
            max_sim = max(_jaccard(token_sets[i], token_sets[j])
                          for j in selected)
            val = lambda_ * _rel[i] - (1.0 - lambda_) * max_sim
            cand = items[i]
            if val > best_val or (
                    val == best_val and best_i is not None
                    and (cand.score, cand.key)
                    > (items[best_i].score, items[best_i].key)):
                best_i, best_val = i, val
        assert best_i is not None
        remaining.remove(best_i)
        selected.append(best_i)
    return [items[i] for i in selected]


class HashEmbedder:
    """Deterministic dependency-free embedder (fallback, not a model).

    Signed token-hashed unigrams+bigrams projected to ``dim`` dims,
    L2-normalized (default 512, ``NM_RETRIEVAL_HASH_DIM``). Same
    feature recipe as memory's hashing embedder, but NOT the same
    vector space — rankings agree on topical overlap, vectors are
    not interchangeable. Similarity is lexical-overlap, not semantic:
    paraphrase needs a real embedder injected by the composition
    root (see :meth:`RetrievalSpine._resolve_embedder`).
    """

    def __init__(self, dim: int | None = None) -> None:
        if dim is None:
            dim = _env_int("NM_RETRIEVAL_HASH_DIM", 512)
            if dim <= 0:
                dim = 512  # env 0/negative = the documented default
        if dim <= 0:
            raise ValueError(f"hash dim must be >= 1, got {dim!r}")
        self.dim = int(dim)
        self.name = f"hash:{self.dim}"

    def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for text in texts:
            vec = [0.0] * self.dim
            toks = tokenize(text)
            # Signed hashing (collisions cancel instead of only adding
            # false similarity) over stemmed unigrams + bigrams, the
            # same feature recipe as memory's hashing embedder.
            feats = [(t, 1.0) for t in toks]
            feats += [(f"{a} {b}", 0.5) for a, b in zip(toks, toks[1:])]
            for feat, weight in feats:
                h = int.from_bytes(
                    hashlib.blake2b(feat.encode(), digest_size=8).digest(),
                    "little")
                sign = 1.0 if (h >> 63) == 0 else -1.0
                vec[h % self.dim] += sign * weight
            norm = math.sqrt(sum(x * x for x in vec))
            out.append([x / norm for x in vec] if norm else vec)
        return out


class _DocCorpus:
    """In-memory corpus adapter over a list of ``{id, text, ...}`` docs."""

    def __init__(self, docs: list[dict[str, Any]], name: str = "docs") -> None:
        self.name = name
        self.docs = docs
        # Unique hit keys: duplicate / missing ids must not collapse
        # distinct documents into one fused hit.  The original id
        # stays in provenance as ``doc_id``.
        self._keys: list[str] = []
        seen: dict[str, int] = {}
        for pos, d in enumerate(docs):
            base = str(d.get("id", "") or f"doc{pos}")
            seen[base] = seen.get(base, 0) + 1
            self._keys.append(
                base if seen[base] == 1 else f"{base}#dup{seen[base]}")
        self._toks = [tokenize(d.get("text", "")) for d in docs]
        # IDF over the corpus, computed once.
        df: dict[str, int] = {}
        for toks in self._toks:
            for tok in set(toks):
                df[tok] = df.get(tok, 0) + 1
        n = max(1, len(docs))
        self._idf = {t: math.log(1.0 + (n - c + 0.5) / (c + 0.5))
                     for t, c in df.items()}
        self._avg_len = (sum(len(t) for t in self._toks) / n) or 1.0
        # Sparse doc vectors per embedder backend, built once:
        # hash embeddings are sparse by construction (~one nonzero
        # per feature), so cosine over the sparse form is orders of
        # magnitude cheaper than dense 512-dim dot products, with
        # identical results (exact zeros dropped only).
        self._sparse_cache: dict[str, list[tuple[dict[int, float], float]]] = {}

    def keyword(self, query: str, *, top: int) -> list[Hit]:
        """Real BM25 (tf saturation + length norm; k1/b configurable
        via NM_RETRIEVAL_BM25_K1 / NM_RETRIEVAL_BM25_B)."""
        q = set(tokenize(query))
        k1 = _env_float("NM_RETRIEVAL_BM25_K1", 1.2)
        b = _env_float("NM_RETRIEVAL_BM25_B", 0.75)
        scored: list[Hit] = []
        for d, toks, key in zip(self.docs, self._toks, self._keys):
            counts: dict[str, int] = {}
            for t in toks:
                if t in q:
                    counts[t] = counts.get(t, 0) + 1
            if not counts:
                continue
            dl = max(1, len(toks))
            score = 0.0
            for t, tf in counts.items():
                denom = tf + k1 * (1.0 - b + b * dl / self._avg_len)
                score += self._idf.get(t, 0.0) * tf * (k1 + 1.0) / denom
            if score > 0:
                prov = {k: v for k, v in d.items()
                        if k not in ("id", "text")}
                prov.setdefault("doc_id", str(d.get("id", "")))
                scored.append(Hit(
                    key=key,
                    text=d.get("text", ""), score=score,
                    source="keyword",
                    scores={"keyword": score},
                    provenance=prov,
                ))
        scored.sort(key=lambda h: (-h.score, h.key))
        return scored if top <= 0 else scored[:top]

    def texts(self) -> list[tuple[str, str]]:
        return list(zip(self._keys,
                        (d.get("text", "") for d in self.docs)))


class RetrievalSpine:
    """Embed → index → fuse → rerank, over any corpus shape.

    A corpus is one of:
    - a list of ``{id, text, ...}`` dicts (in-memory, BM25-lite + cosine);
    - an object with ``search(query, top=...)`` (books.Library shape);
    - an object with ``ask(query, top=...)`` (CanonCorpus shape);
    - an object with ``keyword(query, top=...)`` / ``semantic(...)``.
    """

    def __init__(self, embedder: Any = None) -> None:
        self._embedder = embedder  # resolved lazily
        self._embed_cache: dict[str, list[float]] = {}
        # One spine is shared across parallel lanes (batch search);
        # the cache is lock-guarded and vectors are copied in/out so
        # a caller mutating a returned vector cannot poison it.
        self._cache_lock = threading.Lock()

    # ── embedding ────────────────────────────────────────────────────
    def _resolve_embedder(self) -> Any:
        if self._embedder is not None:
            return self._embedder
        # Layering: L0 retrieval must not import L5 wisdom embeddings.
        # Default is the hash fallback; callers inject a real embedder.
        self._embedder = HashEmbedder()
        return self._embedder

    def embed_query(self, text: str) -> list[float]:
        return self.embed_docs([text])[0]

    def embed_docs(self, texts: list[str]) -> list[list[float]]:
        backend = self._resolve_embedder()
        backend_name = getattr(backend, "name", type(backend).__name__)
        keys = [hashlib.sha256(f"{backend_name}|{t}".encode()).hexdigest()
                for t in texts]
        out: list[list[float] | None] = [None] * len(texts)
        missing_texts: list[str] = []
        missing_keys: list[str] = []
        with self._cache_lock:
            for i, key in enumerate(keys):
                cached = self._embed_cache.get(key)
                if cached is not None:
                    # LRU touch: hot entries survive cap eviction.
                    self._embed_cache[key] = self._embed_cache.pop(key)
                    out[i] = list(cached)
                elif key not in missing_keys:
                    missing_keys.append(key)
                    missing_texts.append(texts[i])
        if missing_texts:
            vecs = self._embed_batch(backend, missing_texts)
            if len(vecs) != len(missing_texts):
                raise ValueError(
                    f"embedder {backend_name!r} returned {len(vecs)} "
                    f"vectors for {len(missing_texts)} texts; refusing "
                    "to silently misalign embeddings")
            dims = {len(v) for v in vecs}
            if len(dims) > 1:
                raise ValueError(
                    f"embedder {backend_name!r} returned mixed "
                    f"dimensions {sorted(dims)}")
            clean = [[float(x) for x in v] for v in vecs]
            with self._cache_lock:
                for key, vec in zip(missing_keys, clean):
                    self._embed_cache[key] = list(vec)
                cap = _env_int("NM_RETRIEVAL_EMBED_CACHE", 0)  # 0=unlimited
                if cap > 0:
                    while len(self._embed_cache) > cap:
                        self._embed_cache.pop(
                            next(iter(self._embed_cache)))
            by_key = dict(zip(missing_keys, clean))
            for i, key in enumerate(keys):
                if out[i] is None:
                    out[i] = list(by_key[key])
        return [v if v is not None else [] for v in out]

    @staticmethod
    def _embed_batch(backend: Any, batch: list[str]) -> list[Any]:
        if isinstance(backend, HashEmbedder):
            return backend.embed(batch)
        if hasattr(backend, "embed_many"):
            # memory Embedder shape: embed(str) / embed_many(list)
            return list(backend.embed_many(batch))
        if hasattr(backend, "embed_documents"):
            return list(backend.embed_documents(batch))
        if hasattr(backend, "embed_query") and len(batch) == 1:
            return [backend.embed_query(batch[0])]
        if hasattr(backend, "embed"):
            try:
                vecs = backend.embed(batch)
            except TypeError:
                vecs = [backend.embed(t) for t in batch]
            # Brain.embed returns (vector, meta) tuples.
            vecs = [v[0] if isinstance(v, tuple) else v for v in vecs]
            if vecs and isinstance(vecs[0], (int, float)):
                vecs = [vecs]  # single-text embedder, one missing
            return list(vecs)
        return HashEmbedder().embed(batch)

    def cache_stats(self) -> dict[str, Any]:
        """Embed-cache observability (entries, backend, cap)."""
        with self._cache_lock:
            entries = len(self._embed_cache)
        backend = self._embedder
        return {"entries": entries,
                "backend": (getattr(backend, "name",
                                    type(backend).__name__)
                            if backend is not None else "unresolved"),
                "cap": _env_int("NM_RETRIEVAL_EMBED_CACHE", 0)}

    # ── per-source search ────────────────────────────────────────────
    def keyword_search(self, corpus: Any, query: str, *,
                       top: int = 10) -> list[Hit]:
        """Lexical search over any corpus shape."""
        if isinstance(corpus, dict):  # adapt_* dict-of-callables shape
            corpus = _DictCorpus(corpus)
        if isinstance(corpus, list):
            return _DocCorpus(corpus).keyword(query, top=top)
        if isinstance(corpus, _DocCorpus):
            return corpus.keyword(query, top=top)
        if hasattr(corpus, "keyword"):
            hits = corpus.keyword(query, top=top) or []
            return [h if isinstance(h, Hit) else self._coerce(h)
                    for h in hits]
        if hasattr(corpus, "search"):
            raw = corpus.search(query, top=top) or []
            return [self._coerce(h, source="keyword") for h in raw]
        if hasattr(corpus, "ask"):
            ans = corpus.ask(query, top=top, mode="keyword")
            return [self._coerce(h, source="keyword")
                    for h in getattr(ans, "passages", [])]
        if hasattr(corpus, "semantic"):
            # Degrade, never raise: score the semantic lane's hits
            # lexically so hybrid still fuses two views.
            q = set(tokenize(query))
            hits = self.semantic_search(corpus, query, top=top,
                                        min_score=0.0)
            for h in hits:
                overlap = len(q & set(tokenize(h.text)))
                h.scores["keyword"] = float(overlap)
                h.score = float(overlap)
                h.source = "keyword"
            ranked = sorted([h for h in hits if h.score > 0],
                            key=lambda h: (-h.score, h.key))
            return ranked if top <= 0 else ranked[:top]
        raise TypeError(f"corpus {type(corpus).__name__!r} has no usable "
                        "keyword search (list | search() | ask() | keyword())")

    def semantic_search(self, corpus: Any, query: str, *,
                        top: int = 10,
                        min_score: float | None = None) -> list[Hit]:
        """Dense cosine search. ``min_score`` is the similarity floor:
        hits below it are dropped, never returned as 'top K of
        anything'. Default floor: NM_RETRIEVAL_MIN_SCORE (0.05)."""
        if min_score is None:
            min_score = _min_score_default()
        if not -1.0 <= min_score <= 1.0:
            raise ValueError(
                f"min_score must be in [-1, 1] (cosine range), "
                f"got {min_score!r}")
        if isinstance(corpus, dict):
            corpus = _DictCorpus(corpus)
        if hasattr(corpus, "semantic") and not isinstance(corpus, list):
            hits = corpus.semantic(query, top=top,
                                   min_score=min_score) or []
            return [h if isinstance(h, Hit) else self._coerce(h)
                    for h in hits]
        if isinstance(corpus, (list, _DocCorpus)):
            adapter = corpus if isinstance(corpus, _DocCorpus) \
                else _DocCorpus(corpus)
            if not adapter.docs:
                return []
            qvec = self.embed_query(query)
            backend_name = getattr(
                self._resolve_embedder(), "name",
                type(self._resolve_embedder()).__name__)
            sparse_docs = adapter._sparse_cache.get(backend_name)
            if sparse_docs is None or len(sparse_docs) != len(adapter.docs):
                vecs = self.embed_docs([d.get("text", "")
                                        for d in adapter.docs])
                sparse_docs = [
                    ({i: x for i, x in enumerate(v) if x != 0.0},
                     math.sqrt(sum(map(_mul, v, v)))) for v in vecs]
                adapter._sparse_cache[backend_name] = sparse_docs
            q_sparse = {i: x for i, x in enumerate(qvec) if x != 0.0}
            q_norm = math.sqrt(sum(map(_mul, qvec, qvec)))
            scored = []
            for d, (d_sparse, d_norm), key in zip(
                    adapter.docs, sparse_docs, adapter._keys):
                if q_norm == 0.0 or d_norm == 0.0:
                    sim = 0.0
                else:
                    # Dot over the smaller side's nonzeros.
                    if len(q_sparse) <= len(d_sparse):
                        dot = sum(x * d_sparse.get(i, 0.0)
                                  for i, x in q_sparse.items())
                    else:
                        dot = sum(x * q_sparse.get(i, 0.0)
                                  for i, x in d_sparse.items())
                    sim = max(-1.0, min(1.0, dot / (q_norm * d_norm)))
                prov = {k: val for k, val in d.items()
                        if k not in ("id", "text")}
                prov.setdefault("doc_id", str(d.get("id", "")))
                scored.append(Hit(
                    key=key, text=d.get("text", ""),
                    score=sim, source="semantic",
                    scores={"semantic": sim}, provenance=prov))
            scored = [h for h in scored if h.score >= min_score]
            scored.sort(key=lambda h: (-h.score, h.key))
            return scored if top <= 0 else scored[:top]
        if hasattr(corpus, "ask"):
            ans = corpus.ask(query, top=top, mode="semantic",
                             min_score=min_score)
            return [self._coerce(h, source="semantic")
                    for h in getattr(ans, "passages", [])]
        if hasattr(corpus, "search") or hasattr(corpus, "keyword"):
            # Degrade, never raise (books.Library shape: FTS only).
            # The keyword lane supplies candidates; the spine embeds
            # and cosine-scores them, so hybrid fuses a real second
            # view instead of dying on the corpus it was built for.
            cands = self.keyword_search(corpus, query, top=_overfetch(top))
            if not cands:
                return []
            qvec = self.embed_query(query)
            vecs = self.embed_docs([h.text for h in cands])
            scored = []
            for h, v in zip(cands, vecs):
                sim = cosine_sim(qvec, v)
                if sim >= min_score:
                    scored.append(Hit(
                        key=h.key, text=h.text, score=sim,
                        source="semantic", scores={"semantic": sim},
                        provenance=dict(h.provenance)))
            scored.sort(key=lambda h: (-h.score, h.key))
            return scored if top <= 0 else scored[:top]
        raise TypeError(f"corpus {type(corpus).__name__!r} has no usable "
                        "semantic search")

    # ── fused search ─────────────────────────────────────────────────
    def search(self, query: str, corpora: Any, *,
               top: int = 5, mode: str = "hybrid",
               min_score: float | None = None, diversify: bool = False,
               mmr_lambda: float | None = None,
               weights: tuple[float, float] = (1.0, 1.0),
               rrf_k: int | None = None,
               ) -> list[Hit]:
        """Full spine: embed → keyword + semantic → RRF fuse → rerank.

        ``corpora`` is one corpus or a list of them; hits from several
        corpora fuse into one ranking keyed by ``source:key``.
        """
        query = (query or "").strip()
        if not query:
            raise ValueError("search() needs a non-empty query")
        if mode not in ("keyword", "semantic", "hybrid"):
            raise ValueError(f"unknown mode {mode!r}")
        if len(weights) != 2 or not all(
                math.isfinite(w) for w in weights):
            raise ValueError(
                f"weights must be two finite numbers, got {weights!r}")
        # top <= 0 = unlimited (owner convention, as with the caps):
        # fetch everything, return everything that clears the floor.
        unlimited = top <= 0
        if isinstance(corpora, (list,)) and corpora and isinstance(
                corpora[0], dict):
            corpora = [corpora]  # a single doc-list corpus, not a list of corpora
        if not isinstance(corpora, list):
            corpora = [corpora]
        if mmr_lambda is None:
            mmr_lambda = _env_float("NM_RETRIEVAL_MMR_LAMBDA", 0.6)
        fetch = _overfetch(top)
        kw_hits: list[Hit] = []
        sem_hits: list[Hit] = []
        multi = len(corpora) > 1
        _used_names: set[str] = set()
        for idx, corpus in enumerate(corpora):
            if isinstance(corpus, list):
                corpus = _DocCorpus(corpus)  # share IDF/tokenize
            name = (getattr(corpus, "name", None)
                    or type(corpus).__name__.lower())
            if name in _used_names:
                name = f"{name}{idx}"
            _used_names.add(name)
            lanes: list[Hit] = []
            if mode in ("keyword", "hybrid"):
                lanes += self.keyword_search(corpus, query, top=fetch)
                kw_hits.extend(lanes)
            if mode in ("semantic", "hybrid"):
                sem = self.semantic_search(corpus, query, top=fetch,
                                           min_score=min_score)
                lanes += sem
                sem_hits.extend(sem)
            if multi:
                # Namespace keys per corpus (docstring contract):
                # same id in two corpora must not fuse into one hit.
                for h in lanes:
                    if not h.key.startswith(f"{name}:"):
                        h.key = f"{name}:{h.key}"
                    h.provenance.setdefault("corpus", name)
        if mode == "keyword":
            ranked = sorted(kw_hits, key=lambda h: (-h.score, h.key))
            fused = ranked
        elif mode == "semantic":
            fused = sorted(sem_hits, key=lambda h: (-h.score, h.key))
        else:
            fused = self._fuse(kw_hits, sem_hits, weights=weights,
                               rrf_k=rrf_k)
        if diversify:
            fused = mmr_rerank(fused, top=top, lambda_=mmr_lambda)
        elif not unlimited:
            fused = fused[:top]
        for i, h in enumerate(fused, 1):
            h.rank = i
        return fused

    def _fuse(self, kw: list[Hit], sem: list[Hit],
              *, weights: tuple[float, float],
              rrf_k: int | None = None) -> list[Hit]:
        by_key: dict[str, Hit] = {}
        for h in kw:
            by_key.setdefault(h.key, Hit(
                key=h.key, text=h.text, source="fused",
                provenance=h.provenance)).scores["keyword"] = h.score
            by_key[h.key].text = by_key[h.key].text or h.text
            by_key[h.key].provenance = (
                by_key[h.key].provenance or h.provenance)
        for h in sem:
            slot = by_key.setdefault(h.key, Hit(
                key=h.key, text=h.text, source="fused",
                provenance=h.provenance))
            slot.scores["semantic"] = h.score
            slot.text = slot.text or h.text
            slot.provenance = slot.provenance or h.provenance
        kw_rank = [h.key for h in sorted(
            kw, key=lambda h: (-h.score, h.key))]
        sem_rank = [h.key for h in sorted(
            sem, key=lambda h: (-h.score, h.key))]
        if rrf_k is None:
            rrf_k = _env_int("NM_RETRIEVAL_RRF_K", 60)
        fused_scores = rrf_fuse([kw_rank, sem_rank], k=rrf_k,
                                weights=list(weights))
        out = []
        for key, score in fused_scores.items():
            hit = by_key[key]
            hit.score = score
            hit.scores["fused"] = score
            out.append(hit)
        out.sort(key=lambda h: (-h.score, h.key))
        return out

    @staticmethod
    def _coerce(raw: Any, *, source: str = "") -> Hit:
        if isinstance(raw, Hit):
            return raw
        if hasattr(raw, "to_dict"):
            d = raw.to_dict()
        elif isinstance(raw, dict):
            d = raw
        else:
            d = {"text": str(raw)}
        text = (d.get("passage") or d.get("snippet") or d.get("text") or "")
        base = str(d.get("book_slug") or d.get("work") or d.get("key")
                   or d.get("book") or d.get("id") or "")
        # Passage-unique key: several passages from one book/work must
        # not collapse into a single fused hit.
        discriminator = next(
            (str(d[f]) for f in ("passage_id", "chunk_id", "id",
                                 "chapter", "section", "offset", "page")
             if d.get(f) not in (None, "")), "")
        if base and discriminator and discriminator != base:
            key = f"{base}#{discriminator}"
        elif base:
            digest = hashlib.sha256(text.encode()).hexdigest()[:8]
            key = f"{base}#{digest}" if text else base
        else:
            key = text[:40]
        score = float(d.get("score", 0.0) or 0.0)
        return Hit(key=key, text=text, score=score,
                   source=source or str(d.get("source", "")),
                   scores={source: score} if source else {},
                   provenance={k: v for k, v in d.items()
                               if k not in ("passage", "snippet",
                                            "text", "score")})


class _DictCorpus:
    """Adapt a dict-of-callables (the historic adapt_* shape) into an
    object the spine's hasattr dispatch can actually use."""

    def __init__(self, mapping: dict[str, Callable[..., Any]],
                 name: str = "dict") -> None:
        self.name = name
        for attr in ("search", "ask", "keyword", "semantic"):
            if callable(mapping.get(attr)):
                setattr(self, attr, mapping[attr])


class _LibraryCorpus:
    name = "books"

    def __init__(self, library: Any) -> None:
        self._library = library

    def search(self, query: str, top: int = 10) -> Any:
        return self._library.search(query, top=top)


class _CanonCorpus:
    name = "wisdom"

    def __init__(self, corpus: Any) -> None:
        self._corpus = corpus

    def ask(self, query: str, top: int = 5, mode: str = "keyword",
            **kw: Any) -> Any:
        return self._corpus.ask(query, top=top, mode=mode, **kw)


def adapt_library(library: Any) -> _LibraryCorpus:
    """Expose a books.Library as a spine corpus (no subclass).

    Hybrid/semantic modes degrade through the spine's embed-the-
    candidates lane, since Library itself is FTS-only."""
    return _LibraryCorpus(library)


def adapt_corpus(corpus: Any) -> _CanonCorpus:
    """Expose a CanonCorpus as a spine corpus (no subclass)."""
    return _CanonCorpus(corpus)
