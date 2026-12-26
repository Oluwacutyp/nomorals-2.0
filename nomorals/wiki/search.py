"""Wiki search: ranked retrieval over the inverted index.

The ranking contract is unchanged from the original linear search —
a title hit outranks a tag hit, a tag hit outranks a body hit, an
exact multi-word phrase outranks all three, and every query token
must hit — but candidates now come from posting-list intersection
(:mod:`nomorals.wiki.index`), so search cost tracks the answer size,
not the corpus size, and never queues behind an index rebuild.
Filters, prefix expansion and zero-result learning (a search that
finds nothing is a failure outcome the department learns from —
it usually means a missing page or a missing alias) ride along.
"""

from __future__ import annotations

import time
from typing import Any

from .learning import record_outcome

__all__ = ["search_pages", "search_with_scores"]


def search_pages(store: Any, query: str, *, limit: int = 20,
                 type: str = "", category: str = "", tag: str = "",
                 parent: str = "", prefix: bool = False) -> list[Any]:
    """Rank the pages matching ``query`` — every query token must hit.

    Returns best-first; an empty query or no match returns ``[]``,
    never a fabricated page.  Optional filters narrow by page
    type/category/tag/parent; ``prefix=True`` also matches indexed
    tokens the query token prefixes.
    """
    query = str(query or "").strip()
    if not query:
        return []
    started = time.perf_counter()
    try:
        from .index import get_index

        results = get_index(store).search(
            query, limit=limit, type=type, category=category,
            tag=tag, parent=parent, prefix=prefix)
    except Exception as exc:  # noqa: BLE001 - record, then surface
        record_outcome("search", False,
                       detail=f"{exc.__class__.__name__}: {exc} query={query!r}",
                       latency_ms=(time.perf_counter() - started) * 1000.0)
        raise
    record_outcome(
        "search", bool(results),
        detail=f"query={query!r} hits={len(results)}",
        latency_ms=(time.perf_counter() - started) * 1000.0)
    return results


def search_with_scores(store: Any, query: str, *,
                       limit: int = 20) -> list[dict[str, Any]]:
    """Search hits with their scores, for surfaces that explain rank."""
    from .index import get_index, tokenize

    index = get_index(store)
    pages = index.search(query, limit=limit)
    tokens = tokenize(query)
    out = []
    for page in pages:
        score = 0.0
        for token in tokens:
            score += index.postings.get(token, {}).get(page.slug, 0)
        if len(tokens) > 1 and str(query).lower() in index.haystack.get(
                page.slug, ""):
            score += 5.0
        out.append({"slug": page.slug, "title": page.title,
                    "type": page.type, "score": score})
    return out
