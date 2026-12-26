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


def _tool_audience(context: Any) -> str:
    """Audience for a brain-tool federated search, from the turn's
    ``context_scope`` (claim #16 layer 3 shape): private only when
    the scope allows cross-chat reads (owner DM). Absent scope is
    restricted — fail closed, model-supplied ``sources`` can never
    widen it."""
    loop_ctx = getattr(context, "loop_ctx", None) or {}
    if not isinstance(loop_ctx, dict):
        return "restricted"
    scope = loop_ctx.get("context_scope")
    if isinstance(scope, dict) and scope.get("allow_cross_chat"):
        return "private"
    return "restricted"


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
            "sources were searched/skipped and why — never silent. "
            "Restricted audiences (any room but the owner DM) get "
            "public sources only; private sources are named "
            "skipped audience_restricted."),
        # Max of what it can reach: memory/docs/code/timeline are
        # private stores, so NET_OUT alone was a capability lie
        # (data_collection/execution hold NET_OUT, no MEM_READ).
        capability=Capability.MEM_READ,
    )
    def federated_search_tool(query: str, *, sources: str = "",
                              limit: int = 10, fusion: str = "",
                              parallel: bool = False) -> dict[str, Any]:
        from ..search.federated import federated_search

        names = [s.strip() for s in sources.split(",") if s.strip()] or None
        audience = _tool_audience(context)
        resp = federated_search(
            query, context=context, sources=names,
            limit=limit if limit > 0 else 1_000_000,
            fusion=fusion or None, parallel=parallel,
            audience=audience)
        out = resp.to_dict()
        if audience == "restricted":
            out["restricted"] = True
            out["audience"] = "public_sources_only"
            out["code"] = "audience_restricted_public_sources_only"
        return out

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
            "relevance floor (-1 = configured default). Private "
            "corpora: restricted audiences (any room but the owner "
            "DM) are refused audience_restricted."),
        capability=Capability.MEM_READ,
    )
    def retrieve_tool(query: str, *, top: int = 5, mode: str = "hybrid",
                      diversify: bool = False,
                      min_score: float = -1.0) -> dict[str, Any]:
        # Books/wisdom are private sources (PR #48 classification):
        # enforce context_scope at execution like memory tools —
        # a MEM_READ-holding actor in a restricted/absent-scope
        # turn must not reach the owner's corpora, and refusal
        # happens before either corpus is even constructed.
        if _tool_audience(context) == "restricted":
            return {"ok": False, "query": query, "hits": [],
                    "restricted": True,
                    "audience": "private_corpora_only",
                    "code": "audience_restricted",
                    "error": "audience_restricted: private corpora "
                             "are not reachable from this audience",
                    "notes": ["books skipped: audience_restricted",
                              "wisdom skipped: audience_restricted"]}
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
