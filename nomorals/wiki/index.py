"""Wiki search index: the indexing department, parallel by shard.

The old search tokenised every page body on every query — O(corpus)
work per keystroke, and index building (had it existed) would have
queued serially behind search.  This specialist owns a real inverted
index instead:

* **Pipeline stages** — tokenise → shard → merge → rank, each stage
  a named specialist step; shards build in parallel lanes
  (per-shard key, owner-interactive lane reserved) so indexing never
  starves search and search never queues behind a rebuild.
* **Cache with a version key** — the index is keyed by the store's
  mutation version; an unchanged wiki reuses it, a changed wiki
  rebuilds exactly once.  Profile-aware sizing: lane width comes
  from the runtime tune (``core.lanes.default_workers``) or the
  owner pin ``NM_WIKI_WORKERS``; capability (full index, phrase,
  filters, related, duplicates) is never reduced on a small
  profile — only scheduling width adapts.
* **Ranking contract preserved** — title hit 3, tag hit 2, body
  hit 1, exact multi-word phrase +5, every query token must hit.
  Filters (type/category/tag/parent), prefix expansion, related
  pages and near-duplicate detection ride the same index.
"""

from __future__ import annotations

import os
import re
import threading
import time
from collections import Counter, defaultdict
from typing import Any, Iterable, Sequence

from .learning import record_outcome

__all__ = [
    "WikiIndex",
    "build_index",
    "duplicate_pages",
    "get_index",
    "index_stats",
    "related_pages",
    "search_index",
    "tokenize",
    "workers",
]

_TOKEN_RE = re.compile(r"[a-z0-9]+")

# One cached index per store path, keyed by store version.  A lock
# guards the cache map only; building happens outside it in lanes.
_CACHE: dict[str, tuple[Any, "WikiIndex"]] = {}
_CACHE_LOCK = threading.Lock()


def tokenize(text: Any) -> set[str]:
    """Lowercase alphanumeric tokens of ``text``."""
    return set(_TOKEN_RE.findall(str(text or "").lower()))


def workers(requested: int | None = None) -> int:
    """Parallel lane width: owner pin → runtime tune → CPU floor.

    Scheduling adapts to the profile; the index itself is always
    complete (capability invariant — never designed down).
    """
    if requested is not None:
        return max(1, int(requested))
    pin = os.environ.get("NM_WIKI_WORKERS", "").strip()
    if pin:
        try:
            return max(1, int(pin))
        except ValueError:
            pass
    try:
        from ..core.lanes import default_workers

        return max(1, default_workers())
    except Exception:  # noqa: BLE001 - sizing must never break search
        return min(32, max(4, (os.cpu_count() or 4) * 2))


class WikiIndex:
    """Inverted index over a page snapshot: token → {slug: field}.

    Fields carry the ranking weights (title/tags/body); summary,
    category and subcategory tokens index as body-weight so a page
    is findable by what it is about, not only what it says.
    """

    def __init__(self, pages: Sequence[Any], *,
                 version: Any = None, build_ms: float = 0.0,
                 shards: int = 1) -> None:
        """Build the merged index from ``pages`` (already tokenised
        shards merge through :meth:`_absorb`)."""
        self.pages: dict[str, Any] = {p.slug: p for p in pages}
        self.version = version
        self.build_ms = build_ms
        self.shards = shards
        self.postings: dict[str, dict[str, int]] = {}
        self.title_tokens: dict[str, set[str]] = {}
        self.tag_tokens: dict[str, set[str]] = {}
        self.body_tokens: dict[str, set[str]] = {}
        self.haystack: dict[str, str] = {}

    # -- pipeline stage: tokenise one shard -------------------------
    @staticmethod
    def _tokenise_shard(pages: Sequence[Any]) -> list[dict[str, Any]]:
        """Tokenise a shard of pages (runs in a parallel lane)."""
        out = []
        for page in pages:
            out.append({
                "slug": page.slug,
                "title": tokenize(page.title),
                "tags": {str(t).strip().lower()
                         for t in (page.tags or []) if str(t).strip()},
                "body": tokenize(" ".join((
                    page.body or "", page.summary or "",
                    page.category or "", page.subcategory or ""))),
                "haystack": f"{page.title}\n{page.body}".lower(),
            })
        return out

    def _absorb(self, shard: Iterable[dict[str, Any]]) -> None:
        """Merge one tokenised shard into the postings (merge stage)."""
        for entry in shard:
            slug = entry["slug"]
            self.title_tokens[slug] = entry["title"]
            self.tag_tokens[slug] = entry["tags"]
            self.body_tokens[slug] = entry["body"]
            self.haystack[slug] = entry["haystack"]
            weighted: dict[str, int] = {}
            for token in entry["body"]:
                weighted[token] = 1
            for token in entry["tags"]:
                weighted[token] = max(weighted.get(token, 0), 2)
            for token in entry["title"]:
                weighted[token] = 3
            for token, weight in weighted.items():
                self.postings.setdefault(token, {})[slug] = weight

    # -- ranking stage ----------------------------------------------
    def search(self, query: str, *, limit: int = 20,
               type: str = "", category: str = "", tag: str = "",
               parent: str = "", prefix: bool = False) -> list[Any]:
        """Rank pages matching every query token, best first.

        Same scoring contract as the original linear search; the
        index only changes how candidates are found (posting-list
        intersection instead of scanning the corpus).  ``prefix``
        additionally matches tokens the query token prefixes.
        """
        if isinstance(limit, bool) or not isinstance(limit, int) \
                or limit < 1:
            raise ValueError("wiki: search limit must be an integer >= 1")
        query = str(query or "").strip()
        tokens = tokenize(query)
        if not tokens:
            return []
        candidate_weights: dict[str, float] | None = None
        for token in tokens:
            hits: dict[str, int] = dict(self.postings.get(token, {}))
            if prefix:
                for indexed, posting in self.postings.items():
                    if indexed != token and indexed.startswith(token):
                        for slug, weight in posting.items():
                            # A prefix hit counts one step below an
                            # exact field hit, never above it.
                            hits[slug] = max(hits.get(slug, 0),
                                             max(1, weight - 1))
            if candidate_weights is None:
                candidate_weights = {s: float(w) for s, w in hits.items()}
            else:
                candidate_weights = {
                    s: candidate_weights[s] + w
                    for s, w in hits.items() if s in candidate_weights}
            if not candidate_weights:
                return []
        assert candidate_weights is not None
        phrase = query.lower()
        scored: list[tuple[float, Any]] = []
        for slug, score in candidate_weights.items():
            page = self.pages[slug]
            if type and page.type != type:
                continue
            if category and page.category.lower() != category.lower():
                continue
            if tag and tag.lower() not in self.tag_tokens.get(slug, set()):
                continue
            if parent and page.parent != parent.lower():
                continue
            if len(tokens) > 1 and phrase in self.haystack.get(slug, ""):
                score += 5.0
            scored.append((score, page))
        scored.sort(key=lambda pair: (-pair[0], pair[1].title.lower()))
        return [page for _, page in scored[:limit]]

    def related(self, slug: str, *, limit: int = 5) -> list[dict[str, Any]]:
        """Pages most related to ``slug`` by shared tokens/tags/links."""
        if isinstance(limit, bool) or not isinstance(limit, int) \
                or limit < 1:
            raise ValueError("wiki: related limit must be an integer >= 1")
        slug = str(slug or "").strip().lower()
        if slug not in self.pages:
            return []
        mine = self.body_tokens.get(slug, set()) | \
            self.title_tokens.get(slug, set())
        my_tags = self.tag_tokens.get(slug, set())
        scored = []
        for other, page in self.pages.items():
            if other == slug:
                continue
            theirs = self.body_tokens.get(other, set()) | \
                self.title_tokens.get(other, set())
            union = mine | theirs
            jaccard = len(mine & theirs) / len(union) if union else 0.0
            tag_overlap = len(my_tags & self.tag_tokens.get(other, set()))
            same_category = bool(
                page.category
                and page.category == self.pages[slug].category)
            score = jaccard + 0.15 * tag_overlap + \
                (0.1 if same_category else 0.0)
            if score > 0:
                scored.append((score, page, jaccard, tag_overlap))
        scored.sort(key=lambda row: (-row[0], row[1].title.lower()))
        return [{"slug": page.slug, "title": page.title,
                 "score": round(score, 4),
                 "token_overlap": round(jaccard, 4),
                 "shared_tags": tag_overlap}
                for score, page, jaccard, tag_overlap
                in scored[:limit]]

    def duplicates(self, *, threshold: float = 0.8) -> list[dict[str, Any]]:
        """Near-duplicate page pairs by body-token Jaccard similarity.

        Candidate pairs come from shared rare tokens via the
        postings, so this is not an O(n²) all-pairs scan.
        """
        import math

        if isinstance(threshold, bool) \
                or not isinstance(threshold, (int, float)) \
                or not math.isfinite(float(threshold)) \
                or not 0.0 <= float(threshold) <= 1.0:
            raise ValueError(
                "wiki: duplicates threshold must be a number in 0..1")
        threshold = float(threshold)
        pair_shared: Counter = Counter()
        for posting in self.postings.values():
            slugs = sorted(posting)
            if len(slugs) > 50:
                continue  # stopword-ish token: no signal, skip the fan-out
            for i, a in enumerate(slugs):
                for b in slugs[i + 1:]:
                    pair_shared[(a, b)] += 1
        out = []
        for (a, b), _shared in pair_shared.items():
            ta = self.body_tokens.get(a, set())
            tb = self.body_tokens.get(b, set())
            union = ta | tb
            if not union:
                continue
            similarity = len(ta & tb) / len(union)
            if similarity >= threshold:
                out.append({"a": a, "b": b,
                            "similarity": round(similarity, 4)})
        out.sort(key=lambda row: -row["similarity"])
        return out

    def stats(self) -> dict[str, Any]:
        """Index metrics: size, vocabulary, build cost, shard count."""
        return {
            "pages": len(self.pages),
            "tokens": len(self.postings),
            "postings": sum(len(p) for p in self.postings.values()),
            "build_ms": round(self.build_ms, 3),
            "shards": self.shards,
            "version": self.version,
        }


def build_index(pages: Sequence[Any], *, version: Any = None,
                max_workers: int | None = None) -> WikiIndex:
    """Build an index, tokenising shards in parallel lanes.

    Small corpora build inline (lane overhead would dominate);
    larger ones shard across the profile-sized lane pool with a
    per-shard key and the owner-interactive lane reserved, so a
    rebuild never starves interactive search.  A lane failure
    falls back to inline building — recovery, never a dead search.
    """
    started = time.perf_counter()
    pages = list(pages)
    width = workers(max_workers)
    index = WikiIndex(pages, version=version)
    if len(pages) < 32 or width <= 1:
        index._absorb(WikiIndex._tokenise_shard(pages))
        index.shards = 1
    else:
        shard_count = min(width * 2, len(pages))
        shards = [pages[i::shard_count] for i in range(shard_count)]
        try:
            from ..core.lanes import BACKGROUND, PriorityLaneExecutor

            with PriorityLaneExecutor(
                    workers=width,
                    thread_name_prefix="nm-wiki-index", work_kind="cpu") as lanes:
                futures = [
                    lanes.submit(WikiIndex._tokenise_shard, shard,
                                 priority=BACKGROUND,
                                 key=f"wiki-index-shard-{i}")
                    for i, shard in enumerate(shards)]
                for future in futures:
                    index._absorb(future.result())
            index.shards = shard_count
        except Exception:  # noqa: BLE001 - fallback: inline rebuild
            index = WikiIndex(pages, version=version)
            index._absorb(WikiIndex._tokenise_shard(pages))
            index.shards = 1
    index.build_ms = (time.perf_counter() - started) * 1000.0
    return index


def get_index(store: Any) -> WikiIndex:
    """The store's index, rebuilt only when the store version moved."""
    path = str(getattr(store, "path", id(store)))
    version = getattr(store, "version", None)
    if version is None:
        pages = store.list_pages()
        version = (len(pages),
                   max((p.updated_at for p in pages), default=""))
    with _CACHE_LOCK:
        cached = _CACHE.get(path)
    if cached is not None and cached[0] == version:
        return cached[1]
    started = time.perf_counter()
    index = build_index(store.list_pages(), version=version)
    with _CACHE_LOCK:
        _CACHE[path] = (version, index)
    record_outcome(
        "index_build", True,
        detail=f"pages={len(index.pages)} tokens={len(index.postings)}",
        latency_ms=(time.perf_counter() - started) * 1000.0)
    return index


def search_index(store: Any, query: str, **kwargs: Any) -> list[Any]:
    """Search via the cached index (the fast path search_pages uses)."""
    return get_index(store).search(query, **kwargs)


def related_pages(store: Any, slug: str, *, limit: int = 5) -> list[dict[str, Any]]:
    """Related pages for ``slug`` from the index."""
    return get_index(store).related(slug, limit=limit)


def duplicate_pages(store: Any, *, threshold: float = 0.8) -> list[dict[str, Any]]:
    """Near-duplicate pairs from the index."""
    return get_index(store).duplicates(threshold=threshold)


def index_stats(store: Any) -> dict[str, Any]:
    """Index metrics for health/status surfaces."""
    return get_index(store).stats()
