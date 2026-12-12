"""Brain tools for federated search + the retrieval spine.

Devon could search the web (``web_search``) and recall memory, but the
federated "everything Devon knows" layer (memory, wisdom, books, docs,
code, timeline, web backends, OSINT) was CLI/API-only, and the
retrieval spine had no surface at all. These tools close that:

- ``federated_search`` — one query across all sources (or a named
  subset), legacy/RRF fusion, honest skipped-source notes.
- ``search_status`` — which backends/sources are actually configured
  (probe verdicts, key env names, never values).
- ``retrieve`` — the retrieval spine over Devon's own corpora
  (books library + wisdom corpus when reachable) with hybrid
  keyword+semantic fusion, relevance floor, optional MMR diversify.
"""

from __future__ import annotations

from typing import Any

from ..core.policy import Capability

__all__ = ["register"]


def register(registry: Any) -> None:
    context = registry.context

    @registry.register(
        "federated_search",
        description=(
            "Search EVERYTHING Devon knows in one query: memory, "
            "wisdom, books, docs, code, timeline, live web backends "
            "and OSINT sources, fused and deduped. sources: comma "
            "list to narrow (e.g. 'memory,books' or 'web_tavily'); "
            "empty = all. fusion: legacy|rrf (empty = configured "
            "default). Returns hits with provenance plus which "
            "sources were searched/skipped and why — never silent."),
        capability=Capability.NET_OUT,
    )
    def federated_search_tool(query: str, *, sources: str = "",
                              limit: int = 10, fusion: str = "",
                              parallel: bool = False) -> dict[str, Any]:
        from ..search.federated import federated_search

        names = [s.strip() for s in sources.split(",") if s.strip()] or None
        resp = federated_search(
            query, context=context, sources=names,
            limit=limit if limit > 0 else 1_000_000,
            fusion=fusion or None, parallel=parallel)
        return resp.to_dict()

    @registry.register(
        "search_status",
        description=(
            "Honest search-backend status: which web backends "
            "(SearXNG/ddgs/Tavily/Serper/Exa/Brave) and local sources "
            "are actually configured right now, probe verdicts, and "
            "the env names that would configure the rest. No network, "
            "no quota, no secret values."),
        capability=Capability.MEM_READ,
    )
    def search_status_tool() -> dict[str, Any]:
        from ..search.status import search_status

        return search_status(context)

    @registry.register(
        "retrieve",
        description=(
            "Retrieval spine over Devon's corpora (books library, "
            "wisdom corpus): hybrid keyword+semantic fusion with "
            "per-lane scores and provenance. mode: hybrid|keyword|"
            "semantic; diversify=True applies MMR so near-duplicates "
            "don't crowd out coverage; min_score is the semantic "
            "relevance floor (-1 = configured default)."),
        capability=Capability.MEM_READ,
    )
    def retrieve_tool(query: str, *, top: int = 5, mode: str = "hybrid",
                      diversify: bool = False,
                      min_score: float = -1.0) -> dict[str, Any]:
        from ..retrieval.spine import (
            RetrievalSpine, adapt_corpus, adapt_library)

        corpora: list[Any] = []
        notes: list[str] = []
        try:
            from ..books.library import Library

            corpora.append(adapt_library(Library(context)))
        except Exception as exc:  # noqa: BLE001 - report, don't die
            notes.append(f"books unavailable: {exc}")
        try:
            from ..wisdom.corpus import CanonCorpus

            corpora.append(adapt_corpus(CanonCorpus(context)))
        except Exception as exc:  # noqa: BLE001
            notes.append(f"wisdom unavailable: {exc}")
        if not corpora:
            return {"query": query, "hits": [], "notes": notes}
        spine = RetrievalSpine()
        hits = spine.search(
            query, corpora, top=top if top > 0 else 1_000_000,
            mode=mode, diversify=diversify,
            min_score=None if min_score < 0 else min_score)
        return {"query": query, "mode": mode, "notes": notes,
                "hits": [h.to_dict() for h in hits]}
