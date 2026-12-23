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

__all__ = [
    "PROVENANCE",
    "MAX_SHELVE_PER_CALL",
    "ABSTRACT_CAP",
    "max_shelve_per_call",
    "abstract_cap",
    "shelve_digestion",
    "retrieve_digested",
    "summarize_digestion",
    "ask_library",
]

import logging
import re
from collections import Counter
from datetime import UTC, datetime
from typing import Any

from ..core.limits import register_cap

_log = logging.getLogger(__name__)

#: provenance marker on every node the reader shelves
PROVENANCE = "impossible_digest"
#: cap per shelve call so one digestion pass cannot flood the graph
#: (default 40). Configurable: NM_IMPOSSIBLE_MAX_SHELVE_PER_CALL
#: overrides; 0 means unlimited (shelve every hit). The no-caps rule:
#: a limit that remains must be user-configurable with unlimited as
#: the default.
MAX_SHELVE_PER_CALL = 40
# Registration only (slice 32): max_shelve_per_call() below already
# reads this knob at call time; 0 = unlimited.
register_cap("NM_IMPOSSIBLE_MAX_SHELVE_PER_CALL", 40, area="impossible",
             what="most nodes shelved per digestion pass (0 = unlimited)")
#: abstract cap — enough to ground an answer, not a full paper dump
#: (default 500 chars). Configurable: NM_IMPOSSIBLE_ABSTRACT_CAP
#: overrides; 0 means unlimited (store the full abstract).
ABSTRACT_CAP = 500
# Registration only (slice 32): abstract_cap() below already reads
# this knob at call time; 0 = unlimited.
register_cap("NM_IMPOSSIBLE_ABSTRACT_CAP", 500, area="impossible",
             what="most abstract chars stored per node (0 = unlimited)")


def max_shelve_per_call() -> float:
    """Shelve cap for one digestion pass — the env override, or default."""
    import os

    raw = os.environ.get("NM_IMPOSSIBLE_MAX_SHELVE_PER_CALL")
    if raw is None or raw == "":
        return MAX_SHELVE_PER_CALL
    try:
        val = float(raw)
    except ValueError:
        return MAX_SHELVE_PER_CALL
    return float("inf") if val <= 0 else val


def abstract_cap() -> float:
    """Abstract cap in chars — the env override, or the default."""
    import os

    raw = os.environ.get("NM_IMPOSSIBLE_ABSTRACT_CAP")
    if raw is None or raw == "":
        return ABSTRACT_CAP
    try:
        val = float(raw)
    except ValueError:
        return ABSTRACT_CAP
    return float("inf") if val <= 0 else val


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
    shelve_cap = max_shelve_per_call()
    shelve_hits = hits if shelve_cap == float("inf") else hits[:int(shelve_cap)]
    abs_cap = abstract_cap()
    try:
        claim_node = graph.upsert_node(
            claim_id, type="claim",
            properties={"problem": (problem or "")[:500],
                        "provenance": PROVENANCE})
        for hit in shelve_hits:
            source = str(hit.get("source") or "unknown")
            hit_domain = _domain_for(source, domain)
            title = (hit.get("title") or hit.get("url") or "untitled").strip()
            abstract = str(hit.get("abstract") or "")
            if abs_cap != float("inf"):
                abstract = abstract[:int(abs_cap)]
            fact = graph.upsert_node(
                title, type="fact",
                properties={
                    "source": source,
                    "url": hit.get("url") or "",
                    "doi": hit.get("doi") or "",
                    "year": str(hit.get("year") or ""),
                    "abstract": abstract,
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


# ------------------------------------------------------- digested synthesis --
# Shelving raw hits is storage, not digestion. The synthesis below is the
# deterministic rung of digesting FOR REAL: each hit becomes a CLAIM (the
# abstract's lead sentence — what the source actually asserts — never a
# raw dump), and terms recurring across independent sources surface as
# CONVERGENCE, so the brain (or the chat card) reworks digested claims
# with provenance instead of parroting titles.

_STOP = frozenset(
    ["the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "with", "at", "by", "from", "as", "is", "are", "was", "were", "be", "been", "being", "this", "that", "these", "those", "it", "its", "we", "our", "their", "they", "them", "than", "then", "into", "over", "under", "between", "using", "used", "use", "can", "could", "may", "might", "also", "however", "results", "study", "paper", "show", "shows", "showed", "found", "new", "high", "low", "based"])
_WORD = re.compile(r"[a-z][a-z\-]{3,}")


def _claim_of(row: dict[str, Any]) -> str:
    abstract = " ".join(str(row.get("abstract") or "").split())
    if abstract:
        # Lead sentence: split on sentence-final punctuation followed by
        # a capital/digit, so "99.5%" and "e.g." do not truncate early.
        parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9])", abstract, maxsplit=1)
        claim = parts[0].strip()
        if len(claim) >= 20:
            return claim[:320]
    title = str(row.get("title") or "").strip()
    return title[:320]


def _convergence(rows: list[dict[str, Any]], limit: int = 6) -> list[str]:
    """Significant terms asserted by 2+ independent hits — where sources
    agree, stated as terms the brain can build on, not a fake consensus
    sentence."""
    counts: Counter[str] = Counter()
    for row in rows:
        text = f"{row.get('title') or ''} {row.get('abstract') or ''}".lower()
        for term in set(_WORD.findall(text)):
            if term not in _STOP:
                counts[term] += 1
    return [t for t, n in counts.most_common(limit * 2) if n >= 2][:limit]


def summarize_digestion(digest_result: dict[str, Any] | None) -> dict[str, Any]:
    """Digest one fetch pass into claims + convergence + verdict.

    ``claims``: [{claim, title, source, year, url, doi}] — provenance on
    every claim. ``verdict`` is verdict-first plain words for cards and
    the brain; it claims only what was actually read.
    """
    rows: list[dict[str, Any]] = []
    for hits in ((digest_result or {}).get("results") or {}).values():
        for row in hits or []:
            if isinstance(row, dict) and row.get("status") == "found":
                rows.append(row)
    claims = [{
        "claim": _claim_of(r),
        "title": str(r.get("title") or ""),
        "source": str(r.get("source") or ""),
        "year": str(r.get("year") or ""),
        "url": str(r.get("url") or ""),
        "doi": str(r.get("doi") or ""),
    } for r in rows[:12]]
    sources = sorted({c["source"] for c in claims if c["source"]})
    convergence = _convergence(rows)
    if not rows:
        verdict = ("Nothing digested — no source returned a hit for this. "
                   "Nothing is claimed from an empty read.")
    else:
        verdict = (f"Digested {len(rows)} hit(s) from "
                   f"{len(sources)} source(s)"
                   + (f"; sources converge on: {', '.join(convergence)}."
                      if convergence else "."))
    return {"hits": len(rows), "claims": claims, "sources": sources,
            "convergence": convergence, "verdict": verdict,
            "provenance": [c["url"] for c in claims if c["url"]]}


def ask_library(graph: Any, question: str, *, domain: str | None = None,
                limit: int = 5) -> dict[str, Any]:
    """Answer a question FROM the shelved Library, any domain.

    Returns digested claims (lead assertions with provenance), the
    convergence across them, and an honest retrieval state:
    ``library`` / ``empty`` / ``unavailable``. Never invents: an empty
    shelf says so and names the next act (read the topic first).
    """
    question = (question or "").strip()
    if graph is None:
        return {"question": question, "retrieval": "unavailable",
                "claims": [], "convergence": [], "provenance": [],
                "verdict": "Library unavailable — no graph to read from."}
    rows = retrieve_digested(graph, question, limit=limit, domain=domain)
    if not rows:
        return {"question": question, "retrieval": "empty", "claims": [],
                "convergence": [], "provenance": [],
                "verdict": "Nothing shelved yet on this — read the topic "
                           "first, then ask again."}
    claims = [{
        "claim": _claim_of(r), "title": r["title"], "source": r["source"],
        "year": r["year"], "url": r["url"], "doi": r["doi"],
        "domain": r["domain"], "digested_at": r["digested_at"],
    } for r in rows]
    convergence = _convergence(rows)
    verdict = (f"From the Library: {len(claims)} digested source(s)"
               + (f" converging on {', '.join(convergence)}."
                  if convergence else "."))
    return {"question": question, "retrieval": "library",
            "claims": claims, "convergence": convergence,
            "provenance": [c["url"] for c in claims if c["url"]],
            "verdict": verdict}
