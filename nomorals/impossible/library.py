"""Impossible's own Library: digested knowledge shelved in the knowledge
graph, retrievable by the brain and every other class.

The reader's digestions used to die in the ledger as hit COUNTS — the
titles/DOIs/URLs it had really fetched were discarded, so nothing the
reader ever read was retrievable afterwards. This module is the shelf:
every digestion pass lands as ``fact`` nodes (one per hit) wired to their
``source`` / ``domain`` / ``claim`` nodes, all provenance-marked
``impossible_digest`` so the Library is Impossible's own shelf *inside*
the shared graph — no duplicate parallel store, and the brain reaches it
through the existing ``agents/kg.py::knowledge_context`` path, which
matches on label + properties text.

The graph is INJECTED (duck-typed: upsert_node / link / recall) — this
package sits at SHARED_LAYER 0 and never imports ``agents`` (layering).
Callers that may import the graph (tools/autonomy.py, the partner runtime)
build ``KnowledgeGraph(db)`` and pass it in.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any

_log = logging.getLogger(__name__)

#: provenance marker on every node the reader shelves
PROVENANCE = "impossible_digest"
#: cap per shelve call so one digestion pass cannot flood the graph
MAX_SHELVE_PER_CALL = 40
#: abstract cap — enough to ground an answer, not a full paper dump
ABSTRACT_CAP = 500


def _domain_for(source: str, explicit: str | None) -> str:
    if explicit:
        return explicit
    try:
        from .sources import SOURCES
        # Fetchers report display-case source labels ("arXiv", "OpenAlex"),
        # not registry keys — match case-insensitively on key or name.
        want = (source or "").strip().lower()
        for key, entry in SOURCES.items():
            if key.lower() == want or str(entry.get("name") or "").lower() == want:
                domains = entry.get("domains") or []
                if domains:
                    return domains[0]
    except Exception:  # noqa: BLE001 - shelving must never fail on lookup
        pass
    return "general"


def shelve_digestion(graph: Any, *, claim_id: str, problem: str,
                     digest_result: dict[str, Any] | None,
                     domain: str | None = None) -> dict[str, Any]:
    """Shelve one digestion pass into the graph.

    Found hits become ``fact`` nodes (title label; properties carry
    source/url/doi/year/abstract capped at 500 chars/domain/digested_at/
    claim_id/problem) plus ``source`` / ``domain`` / ``claim`` nodes and
    ``sourced_from`` / ``about`` / ``answers`` edges. Upsert is
    idempotent on (label, type): re-shelving the same hit refreshes its
    properties instead of duplicating it. Never raises: a graph failure
    returns ``{"shelved": 0, ...}`` with the error named, so a tick that
    cannot shelve still records its ledger entry.
    """
    if graph is None or not digest_result:
        return {"shelved": 0, "nodes": [], "edges": 0}
    results = digest_result.get("results") or {}
    hits: list[dict[str, Any]] = []
    for rows in results.values():
        for row in rows or []:
            if isinstance(row, dict) and row.get("status") == "found":
                hits.append(row)
    if not hits:
        return {"shelved": 0, "nodes": [], "edges": 0}
    shelved = 0
    node_ids: list[str] = []
    edge_count = 0
    digested_at = datetime.now(UTC).isoformat()
    try:
        claim_node = graph.upsert_node(
            claim_id, type="claim",
            properties={"problem": (problem or "")[:500],
                        "provenance": PROVENANCE})
        for hit in hits[:MAX_SHELVE_PER_CALL]:
            source = str(hit.get("source") or "unknown")
            hit_domain = _domain_for(source, domain)
            title = (hit.get("title") or hit.get("url") or "untitled").strip()
            fact = graph.upsert_node(
                title, type="fact",
                properties={
                    "source": source,
                    "url": hit.get("url") or "",
                    "doi": hit.get("doi") or "",
                    "year": str(hit.get("year") or ""),
                    "abstract": str(hit.get("abstract") or "")[:ABSTRACT_CAP],
                    "domain": hit_domain,
                    "digested_at": digested_at,
                    "claim_id": claim_id,
                    "problem": (problem or "")[:500],
                    "provenance": PROVENANCE,
                })
            source_node = graph.upsert_node(
                source, type="source", properties={"provenance": PROVENANCE})
            domain_node = graph.upsert_node(
                hit_domain, type="domain",
                properties={"provenance": PROVENANCE})
            for src_id, dst_id, rel in (
                    (fact.id, source_node.id, "sourced_from"),
                    (fact.id, domain_node.id, "about"),
                    (fact.id, claim_node.id, "answers")):
                if graph.link(src_id, dst_id, rel) is not None:
                    edge_count += 1
            node_ids.append(fact.id)
            shelved += 1
    except Exception as exc:  # noqa: BLE001 - shelving never breaks a tick
        _log.warning("impossible shelving failed for %s: %s", claim_id, exc)
        return {"shelved": shelved, "nodes": node_ids, "edges": edge_count,
                "error": str(exc)}
    return {"shelved": shelved, "nodes": node_ids, "edges": edge_count}


def retrieve_digested(graph: Any, query: str, limit: int = 5,
                      domain: str | None = None) -> list[dict[str, Any]]:
    """Structured rows for digested hits matching ``query``.

    Reads back through the graph's recall (label + properties text), then
    keeps only Impossible-shelved ``fact`` nodes (provenance-marked), so a
    physics question returns the reader's digests and not unrelated graph
    noise. Never raises: a graph failure returns [].
    """
    if graph is None or not (query or "").strip():
        return []
    try:
        recalled = graph.recall(query, limit=max(limit * 2, limit))
    except Exception as exc:  # noqa: BLE001 - retrieval never breaks a reply
        _log.warning("impossible retrieval failed: %s", exc)
        return []
    rows: list[dict[str, Any]] = []
    for node in recalled:
        if node.get("type") != "fact":
            continue
        props = node.get("properties") or {}
        if props.get("provenance") != PROVENANCE:
            continue
        if domain and props.get("domain") != domain:
            continue
        rows.append({
            "title": node.get("label") or "",
            "source": props.get("source") or "",
            "url": props.get("url") or "",
            "doi": props.get("doi") or "",
            "year": props.get("year") or "",
            "abstract": props.get("abstract") or "",
            "domain": props.get("domain") or "",
            "claim_id": props.get("claim_id") or "",
            "problem": props.get("problem") or "",
            "digested_at": props.get("digested_at") or "",
        })
        if len(rows) >= limit:
            break
    return rows
