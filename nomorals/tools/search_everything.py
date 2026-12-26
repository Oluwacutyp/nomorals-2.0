"""Federated search Devon surface: one plain-word organ over every source.

The brain already had ``federated_search`` / ``search_status`` /
``retrieve`` (tools/federated_search.py) and the search organ under
them, but no plain-word / HTTP surface, no declared graph dimensions,
and an unbounded limit leg (``limit <= 0`` became 1,000,000). This
organ is that surface, composing the existing organs, never
reimplementing them:

- ``status``   — which backends/sources are configured (no network).
- ``sources``  — the source vocabulary + fusion modes, named.
- ``search``   — one query across memory/wisdom/books/docs/code/
  timeline/web/OSINT, legacy|rrf fusion, paged, provenance per hit,
  searched/skipped sources named with reasons — never silent.
- ``retrieve`` — retrieval spine over Devon's corpora, paged.
- ``ask``      — plain words: "search everything for tide charts in
  memory, books", "which search sources are configured".

Audience is fail-closed (claim #16): private sources
(memory/wisdom/books/docs/code/timeline) run only for a private
audience — the owner DM scope (``allow_cross_chat``) or an explicit
owner-surface opt-in. Absent/group/stranger scope is restricted:
private sources are named skipped ``audience_restricted`` before
search, retrieve over books/wisdom is refused, and any private hit
a rung returns anyway is dropped. Capability is MEM_READ, the max
reachable; NET_OUT alone never reaches private stores.

Every hit carries provenance {source, rank, fusion, retrieved_at}
merged over the source's own provenance. A rung that errors is named
in sources_skipped / notes, never dressed as zero hits. Caps are
refusals, not silent clamps: query <= 500 chars, limit 1..50,
offset 0..150, fetch window <= 200, deadline 1..60s.
"""

from __future__ import annotations

import re
import time
from typing import Any, Callable

__all__ = ["search_everything", "register", "ACTIONS", "MAX_LIMIT",
           "PRIVATE_SOURCES", "audience_from_context"]

ACTIONS = ("status", "sources", "search", "retrieve", "ask")
MAX_LIMIT = 50
MAX_OFFSET = 150
MAX_QUERY = 500
FUSIONS = ("legacy", "rrf")
MODES = ("hybrid", "keyword", "semantic")
AUDIENCES = ("private", "restricted")
#: Owner stores/library. Must match search.sources.PRIVATE_SOURCE_NAMES
#: (pinned by test); kept local so this organ can fail closed even
#: before the search package imports.
PRIVATE_SOURCES = frozenset({
    "memory", "wisdom", "books", "docs", "code", "timeline",
})


def audience_from_context(context: Any) -> str:
    """Private only when the turn scope allows cross-chat reads
    (owner DM). Absent/malformed/group scope is restricted."""
    loop_ctx = getattr(context, "loop_ctx", None)
    if not isinstance(loop_ctx, dict):
        return "restricted"
    scope = loop_ctx.get("context_scope")
    if isinstance(scope, dict) and scope.get("allow_cross_chat"):
        return "private"
    return "restricted"


def _resolve_audience(audience: str | None,
                      context: Any) -> str | dict:
    if audience is None:
        return audience_from_context(context)
    if audience not in AUDIENCES:
        return _bad(f"audience must be one of {AUDIENCES}")
    return audience


def _audience_shape(audience: str) -> dict[str, Any]:
    if audience == "restricted":
        return {"audience": "public_sources_only",
                "restricted": True,
                "code": "audience_restricted_public_sources_only"}
    return {"audience": "private", "restricted": False}


def _bad(msg: str) -> dict[str, Any]:
    return {"ok": False, "error_kind": "bad_input", "error": msg}


def _check_int(name: str, value: Any, lo: int, hi: int) -> int | dict:
    if isinstance(value, bool) or not isinstance(value, int):
        return _bad(f"{name} must be an integer, got {value!r}")
    if not lo <= value <= hi:
        return _bad(f"{name} must be {lo}..{hi}, got {value}")
    return value


def _names(raw: Any, field: str) -> list[str] | dict:
    if raw is None or raw == "":
        return []
    if isinstance(raw, str):
        items = [s.strip() for s in raw.split(",") if s.strip()]
    elif isinstance(raw, (list, tuple)):
        items = []
        for item in raw:
            if not isinstance(item, str) or not item.strip():
                return _bad(f"{field} entries must be non-empty strings")
            items.append(item.strip())
    else:
        return _bad(f"{field} must be a comma list or list of strings")
    if len(items) > 32:
        return _bad(f"{field} accepts at most 32 entries")
    for item in items:
        if not re.fullmatch(r"[A-Za-z0-9_.\-]{1,64}", item):
            return _bad(f"{field} entry {item!r} is not a plain name")
    return items


def parse_ask(text: str) -> dict[str, Any]:
    """Plain words -> structured call. Unknown shapes refuse named."""
    t = " ".join((text or "").strip().split())
    if not t:
        return _bad("ask text must not be empty")
    low = t.lower()
    if re.search(r"\b(which|what)\b.*\b(sources|backends)\b.*"
                 r"\b(configured|available|search)\b", low) or \
            low in ("search status", "which sources are configured"):
        return {"action": "status"}
    if low in ("list search sources", "search sources", "sources"):
        return {"action": "sources"}
    m = re.match(
        r"(?:search|find|look up|lookup)(?: everything| all sources|"
        r" devon)?(?: for)?\s+(.+)", t, re.IGNORECASE)
    if not m:
        return _bad(
            "could not parse plain words; try 'search everything for "
            "<query>', optionally 'in memory, books', or 'which "
            "search sources are configured'")
    rest = m.group(1).strip()
    sources: list[str] = []
    sm = re.search(r"\s+in\s+([a-z0-9_,\s]+)$", rest, re.IGNORECASE)
    if sm and "," in sm.group(1) or (sm and sm.group(1).strip().lower()
                                     in ("memory", "books", "wisdom",
                                         "docs", "code", "timeline")):
        sources = [s.strip().lower() for s in sm.group(1).split(",")
                   if s.strip()]
        rest = rest[:sm.start()].strip()
    if not rest:
        return _bad("search query must not be empty")
    return {"action": "search", "query": rest, "sources": sources}


def _default_search(context: Any) -> Callable[..., dict[str, Any]]:
    def run(**kw: Any) -> dict[str, Any]:
        from ..search.federated import federated_search

        return federated_search(context=context, **kw).to_dict()
    return run


def _default_status(context: Any) -> Callable[[], dict[str, Any]]:
    def run() -> dict[str, Any]:
        from ..search.status import search_status

        return search_status(context)
    return run


def _default_sources() -> Callable[[], dict[str, Any]]:
    def run() -> dict[str, Any]:
        from ..search.sources import valid_source_names, valid_types

        return {"sources": list(valid_source_names()),
                "types": list(valid_types())}
    return run


def _default_retrieve(context: Any) -> Callable[..., dict[str, Any]]:
    def run(query: str, *, top: int, mode: str,
            diversify: bool) -> dict[str, Any]:
        from ..retrieval.spine import (
            RetrievalSpine, adapt_corpus, adapt_library)

        corpora: list[Any] = []
        notes: list[str] = []
        try:
            from ..books.library import Library

            corpora.append(adapt_library(Library(context)))
        except Exception as exc:  # noqa: BLE001 - named, not silent
            notes.append(f"books unavailable: {exc}")
        try:
            from ..wisdom.corpus import CanonCorpus

            corpora.append(adapt_corpus(CanonCorpus(context)))
        except Exception as exc:  # noqa: BLE001
            notes.append(f"wisdom unavailable: {exc}")
        if not corpora:
            return {"hits": [], "notes": notes,
                    "sources_searched": [],
                    "sources_skipped": {"books+wisdom": "; ".join(notes)}}
        hits = RetrievalSpine().search(
            query, corpora, top=top, mode=mode, diversify=diversify)
        return {"hits": [h.to_dict() for h in hits], "notes": notes,
                "sources_searched": ["books", "wisdom"],
                "sources_skipped": {}}
    return run


def _page(hits: list[dict[str, Any]], *, limit: int, offset: int,
          fusion: str, retrieved_at: float) -> list[dict[str, Any]]:
    out = []
    for rank, hit in enumerate(hits[offset:offset + limit],
                               start=offset + 1):
        row = dict(hit)
        prov = dict(row.get("provenance") or {})
        prov.update({"source": row.get("source", ""),
                     "rank": rank, "fusion": fusion,
                     "retrieved_at": retrieved_at,
                     "organ": "search_everything"})
        row["provenance"] = prov
        row["rank"] = rank
        out.append(row)
    return out


def search_everything(
    action: str = "status", query: str = "", text: str = "",
    sources: Any = "", types: Any = "", fusion: str = "",
    mode: str = "hybrid", limit: int = 10, offset: int = 0,
    since: str = "", before: str = "", parallel: bool = False,
    diversify: bool = False, deadline_s: int = 30,
    *, context: Any = None, audience: str | None = None,
    _search: Callable[..., dict[str, Any]] | None = None,
    _status: Callable[[], dict[str, Any]] | None = None,
    _sources: Callable[[], dict[str, Any]] | None = None,
    _retrieve: Callable[..., dict[str, Any]] | None = None,
    _now: Callable[[], float] = time.time,
) -> dict[str, Any]:
    if not isinstance(action, str) or action.strip().lower() not in ACTIONS:
        return _bad(f"action must be one of {ACTIONS}, got {action!r}")
    action = action.strip().lower()
    resolved_audience = _resolve_audience(audience, context)
    if isinstance(resolved_audience, dict):
        return resolved_audience
    audience = resolved_audience
    if action == "ask":
        parsed = parse_ask(text or query)
        if parsed.get("ok") is False:
            return parsed
        action = parsed["action"]
        query = parsed.get("query", query)
        if parsed.get("sources"):
            sources = parsed["sources"]
    if action == "status":
        try:
            out = (_status or _default_status(context))()
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error_kind": "rung_failed",
                    **_audience_shape(audience),
                    "error": f"search status rung failed: {exc}"}
        return {"ok": True, "action": "status", "status": out,
                **_audience_shape(audience),
                "provenance": {"organ": "search_everything",
                               "retrieved_at": _now(),
                               "network": "none claimed"}}
    if action == "sources":
        try:
            out = (_sources or _default_sources())()
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error_kind": "rung_failed",
                    **_audience_shape(audience),
                    "error": f"source vocabulary rung failed: {exc}"}
        return {"ok": True, "action": "sources", **out,
                **_audience_shape(audience),
                "private_sources": sorted(PRIVATE_SOURCES),
                "fusions": list(FUSIONS), "modes": list(MODES),
                "caps": {"limit": MAX_LIMIT, "offset": MAX_OFFSET,
                         "query_chars": MAX_QUERY}}
    # search / retrieve share validation
    if not isinstance(query, str) or not query.strip():
        return _bad("query must be a non-empty string")
    query = query.strip()
    if len(query) > MAX_QUERY:
        return _bad(f"query must be <= {MAX_QUERY} chars")
    limit = _check_int("limit", limit, 1, MAX_LIMIT)
    if isinstance(limit, dict):
        return limit
    offset = _check_int("offset", offset, 0, MAX_OFFSET)
    if isinstance(offset, dict):
        return offset
    for name, value in (("parallel", parallel), ("diversify", diversify)):
        if not isinstance(value, bool):
            return _bad(f"{name} must be a boolean")
    fetch = limit + offset
    retrieved_at = _now()
    if action == "retrieve":
        if audience == "restricted":
            return {"ok": False,
                    "error_kind": "audience_restricted",
                    "code": "audience_restricted",
                    **_audience_shape(audience),
                    "error": "audience_restricted: retrieve over "
                             "books/wisdom is private-corpus only"}
        if mode not in MODES:
            return _bad(f"mode must be one of {MODES}, got {mode!r}")
        try:
            out = (_retrieve or _default_retrieve(context))(
                query, top=fetch, mode=mode, diversify=diversify)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error_kind": "rung_failed",
                    "error": f"retrieve rung failed: {exc}"}
        hits = list(out.get("hits") or [])
        return {"ok": True, "action": "retrieve", "query": query,
                **_audience_shape(audience),
                "mode": mode, "total": len(hits),
                "limit": limit, "offset": offset,
                "hits": _page(hits, limit=limit, offset=offset,
                              fusion=mode, retrieved_at=retrieved_at),
                "sources_searched": out.get("sources_searched", []),
                "sources_skipped": out.get("sources_skipped", {}),
                "notes": out.get("notes", [])}
    # search
    src = _names(sources, "sources")
    if isinstance(src, dict):
        return src
    typ = _names(types, "types")
    if isinstance(typ, dict):
        return typ
    if fusion and fusion not in FUSIONS:
        return _bad(f"fusion must be one of {FUSIONS} or empty")
    deadline_s = _check_int("deadline_s", deadline_s, 1, 60)
    if isinstance(deadline_s, dict):
        return deadline_s
    for name, value in (("since", since), ("before", before)):
        if not isinstance(value, str) or len(value) > 64:
            return _bad(f"{name} must be a short date string")
    audience_skipped: dict[str, str] = {}
    if audience == "restricted" and src:
        kept = []
        for name in src:
            if name in PRIVATE_SOURCES:
                audience_skipped[name] = (
                    "audience_restricted: private source not "
                    "reachable from this audience")
            else:
                kept.append(name)
        src = kept
        if not src:
            return {"ok": True, "action": "search", "query": query,
                    **_audience_shape(audience),
                    "fusion": fusion or "configured-default",
                    "total": 0, "deduped": 0,
                    "limit": limit, "offset": offset, "hits": [],
                    "sources_searched": [],
                    "sources_skipped": audience_skipped,
                    "timings": {}, "elapsed": 0,
                    "notes": ["zero hits: every requested source "
                              "was audience_restricted"]}
    try:
        out = (_search or _default_search(context))(
            query=query, sources=src or None, limit=fetch,
            types=typ or None, since=since or None,
            before=before or None, fusion=fusion or None,
            parallel=parallel, deadline_s=float(deadline_s),
            audience=audience)
    except Exception as exc:  # noqa: BLE001 - unknown source/type/date
        return {"ok": False, "error_kind": "bad_input",
                "error": f"federated search refused: {exc}"}
    hits = list(out.get("hits") or [])
    notes: list[str] = []
    if audience == "restricted":
        # Belt to the pre-filter braces: a rung that returns a
        # private hit anyway never reaches the caller.
        kept_hits = [h for h in hits
                     if h.get("source") not in PRIVATE_SOURCES]
        dropped = len(hits) - len(kept_hits)
        if dropped:
            notes.append(
                f"audience filter dropped {dropped} private-source "
                "hit(s) returned by a rung")
            for h in hits:
                if h.get("source") in PRIVATE_SOURCES:
                    audience_skipped.setdefault(
                        str(h.get("source")),
                        "audience_restricted: private source not "
                        "reachable from this audience")
        hits = kept_hits
    if not hits:
        notes.append("zero hits: sources_searched/skipped name "
                     "exactly what ran and what did not")
    skipped = dict(out.get("sources_skipped", {}))
    skipped.update(audience_skipped)
    used_fusion = fusion or "configured-default"
    return {"ok": True, "action": "search", "query": query,
            **_audience_shape(audience),
            "fusion": used_fusion, "total": len(hits),
            "deduped": out.get("deduped", 0),
            "limit": limit, "offset": offset,
            "hits": _page(hits, limit=limit, offset=offset,
                          fusion=used_fusion,
                          retrieved_at=retrieved_at),
            "sources_searched": out.get("sources_searched", []),
            "sources_skipped": skipped,
            "timings": out.get("timings", {}),
            "elapsed": out.get("elapsed"),
            "notes": notes}


def register(registry: Any) -> None:
    from ..core.policy import Capability

    # Never capture registry.context here: the registry stamps a
    # per-turn copy carrying loop_ctx/context_scope, so the tool
    # reads registry.context fresh on every call below.

    @registry.register(
        "search_everything",
        description=(
            "Federated search Devon surface: one query across "
            "memory, wisdom, books, docs, code, timeline, web and "
            "OSINT, fused legacy|rrf, paged, provenance on every "
            "hit, searched/skipped sources named. Plain words: "
            "'search everything for tide charts in memory, books', "
            "'which search sources are configured'. Actions: "
            "status|sources|search|retrieve|ask. Restricted "
            "audiences (any room but the owner DM) get public "
            "sources only; private sources are named skipped "
            "audience_restricted and retrieve is refused."),
        # Max reachable is private stores (memory/docs/code/
        # timeline/books/wisdom): NET_OUT alone was a capability
        # lie — data_collection/execution hold NET_OUT, no
        # MEM_READ, and must never reach the memory leg.
        capability=Capability.MEM_READ,
        action_capabilities={
            "status": Capability.MEM_READ,
            "sources": Capability.MEM_READ,
            "search": Capability.MEM_READ,
            "retrieve": Capability.MEM_READ,
            "ask": Capability.MEM_READ,
        },
        needs_brain=False,
        annotations={"idempotent": True, "open_world": True},
        metadata={"graph": {
            "inputs": ["text.query", "search.sources"],
            "outputs": ["search.hits", "search.status"],
            "cost": ["network", "local"],
            "latency": ["network", "local"],
            "idempotency": "true",
            "surfaces": ["brain", "http"],
        }},
        parameters={
            "action": "str — status|sources|search|retrieve|ask",
            "query": "str — search query (<=500 chars)",
            "text": "str — plain words for ask",
            "sources": "str — comma list to narrow, empty = fan-out",
            "types": "str — comma list of result types",
            "fusion": "str — legacy|rrf, empty = configured",
            "mode": "str — retrieve hybrid|keyword|semantic",
            "limit": "int — page size 1..50",
            "offset": "int — page offset 0..150",
            "since": "str — date floor", "before": "str — date ceiling",
            "parallel": "bool — parallel source fan-out",
            "diversify": "bool — retrieve MMR diversify",
            "deadline_s": "int — overall budget 1..60",
        },
        examples=["search everything for tide charts",
                  "which search sources are configured",
                  "search everything for Anu in memory, books"],
    )
    def search_everything_tool(
            action: str = "status", query: str = "", text: str = "",
            sources: str = "", types: str = "", fusion: str = "",
            mode: str = "hybrid", limit: int = 10, offset: int = 0,
            since: str = "", before: str = "", parallel: bool = False,
            diversify: bool = False,
            deadline_s: int = 30) -> dict[str, Any]:
        return search_everything(
            action=action, query=query, text=text, sources=sources,
            types=types, fusion=fusion, mode=mode, limit=limit,
            offset=offset, since=since, before=before,
            parallel=parallel, diversify=diversify,
            deadline_s=deadline_s,
            context=getattr(registry, "context", None))
