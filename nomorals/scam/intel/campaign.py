"""Campaign department: batch assessment + clustering + explain.

One scam message is an incident; the same wallet/domain/phone
across twenty messages is a campaign.  This department assesses
batches on the department's parallel lanes (per-key ordering,
error isolation, owner-unlimited width), enriches each verdict
with identity evidence and extracted indicators, optionally
records verdicts into the durable store and applies owner
allow/block lists, then clusters messages by shared indicators
(union-find) so a campaign is visible as one operation with its
infrastructure listed.  ``explain`` renders any verdict as an
auditable evidence table: what fired, how strong, what was
*not* checked.
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping, Optional, Sequence

__all__ = [
    "assess_batch",
    "cluster_campaigns",
    "enrich_assessment",
    "explain",
]


def _record(action: str, success: bool, *, detail: str = "",
            status: Optional[str] = None) -> None:
    """Department-learning hook, fail-open, true labels."""
    try:
        from ..department import record_outcome

        record_outcome(action, success, detail=detail, status=status)
    except Exception:  # noqa: BLE001 — fail-open by contract
        pass


def enrich_assessment(text: str,
                      result: Optional[Mapping[str, Any]] = None,
                      *, store: Any = None) -> dict[str, Any]:
    """One assessment + identity evidence + indicators (+ lists)."""
    from ..signals import assess

    from .identity import assess_domain, extract_indicators

    verdict = dict(result) if result is not None else assess(text)
    indicators = extract_indicators(text)
    domain_reports = [assess_domain(domain)
                      for domain in indicators["domains"]]
    identity_flags = sorted({
        flag for report in domain_reports
        for flag in report["flags"]})
    verdict["indicators"] = indicators
    verdict["domain_reports"] = domain_reports
    verdict["identity_flags"] = identity_flags
    flat = [value for values in indicators.values()
            for value in values]
    if store is not None:
        verdict = store.apply_lists(verdict, flat)
        store.record_verdict(verdict, text=text, indicators=flat)
    return verdict


def assess_batch(texts: Sequence[str], *,
                 workers: Optional[int] = None,
                 store: Any = None) -> list[dict[str, Any]]:
    """Assess many messages on parallel lanes, order preserved.

    One bad item yields an error slot, never sinks the batch.
    With a ``store``, verdicts persist and owner lists apply.
    """
    from ..department import parallel_map

    def one(text: str) -> dict[str, Any]:
        return enrich_assessment(text, store=store)

    results = parallel_map(one, list(texts), workers=workers,
                           capture_errors=True)
    ok = sum(1 for r in results if isinstance(r, dict)
             and r.get("ok") is not False)
    _record("assess_batch", ok == len(results),
            detail=f"batch={len(results)} ok={ok}",
            status=None if ok == len(results) else "errored")
    return results


def cluster_campaigns(results: Sequence[Mapping[str, Any]]
                      ) -> list[dict[str, Any]]:
    """Cluster assessments sharing indicators (union-find).

    Two messages sharing a domain, wallet, phone, email or IBAN
    are one campaign.  Singletons are returned as size-1
    clusters so nothing disappears from the accounting.
    """
    parent = list(range(len(results)))

    def find(node: int) -> int:
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    def union(a: int, b: int) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    owner: dict[str, int] = {}
    for index, result in enumerate(results):
        indicators = result.get("indicators") or {}
        flat = [str(v).lower() for values in indicators.values()
                for v in values]
        for indicator in flat:
            if indicator in owner:
                union(index, owner[indicator])
            else:
                owner[indicator] = index
    groups: dict[int, list[int]] = {}
    for index in range(len(results)):
        groups.setdefault(find(index), []).append(index)
    campaigns: list[dict[str, Any]] = []
    for members in groups.values():
        shared: dict[str, int] = {}
        flags: dict[str, int] = {}
        verdicts: dict[str, int] = {}
        scores: list[float] = []
        for index in members:
            result = results[index]
            for values in (result.get("indicators") or {}).values():
                for value in values:
                    key = str(value).lower()
                    shared[key] = shared.get(key, 0) + 1
            for flag in result.get("flags") or []:
                flags[flag] = flags.get(flag, 0) + 1
            verdict = str(result.get("verdict") or "unknown")
            verdicts[verdict] = verdicts.get(verdict, 0) + 1
            if isinstance(result.get("score"), (int, float)):
                scores.append(float(result["score"]))
        campaigns.append({
            "members": members,
            "size": len(members),
            "shared_indicators": {
                k: v for k, v in sorted(shared.items())
                if v > 1},
            "indicators": sorted(shared),
            "flags": dict(sorted(flags.items())),
            "verdicts": dict(sorted(verdicts.items())),
            "max_score": max(scores) if scores else None,
            "mean_score": round(sum(scores) / len(scores), 4)
            if scores else None,
        })
    campaigns.sort(key=lambda c: (-c["size"],
                                  -(c["max_score"] or 0)))
    _record("cluster_campaigns", True,
            detail=f"messages={len(results)} "
                   f"campaigns={len(campaigns)} "
                   f"largest={campaigns[0]['size'] if campaigns else 0}")
    return campaigns


def explain(result: Mapping[str, Any]) -> dict[str, Any]:
    """Auditable evidence table for one verdict.

    States what fired, the identity evidence, the indicators,
    any owner override, and — honestly — what was not checked
    (sender identity verification, live feeds) unless the result
    itself carries that evidence.
    """
    evidence: list[dict[str, Any]] = []
    for flag in result.get("flags") or []:
        evidence.append({"kind": "signal", "id": flag})
    for report in result.get("domain_reports") or []:
        for flag in report.get("flags") or []:
            evidence.append({"kind": "identity", "id": flag,
                             "domain": report.get("domain"),
                             "weight": report.get("weight")})
    not_checked = []
    if result.get("heuristic", True):
        not_checked.append(
            "live threat feeds (heuristic scoring only)")
    not_checked.append("sender identity verification")
    return {
        "verdict": result.get("verdict"),
        "score": result.get("score"),
        "heuristic": result.get("heuristic", True),
        "owner_override": result.get("owner_override", ""),
        "heuristic_verdict": result.get("heuristic_verdict"),
        "evidence": evidence,
        "reasons": list(result.get("reasons") or []),
        "indicators": result.get("indicators") or {},
        "not_checked": not_checked,
        "summary": (
            f"{result.get('verdict')} "
            f"(score {result.get('score')}) from "
            f"{len(evidence)} evidence item(s)"
            + (f"; owner {result['owner_override']} override "
               f"over heuristic "
               f"{result.get('heuristic_verdict')}"
               if result.get("owner_override") else "")),
    }
