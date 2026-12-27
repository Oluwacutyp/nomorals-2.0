"""Verification direction department: summary, gaps, query, diff.

Decides what the studio verifies next: ranks every gap by
severity and domain risk (registered weights included), names
the weakest domains, filters rows for every consumer, diffs two
matrix builds (upgrades AND downgrades, evidence changes), and
reports per-department workload for the run.
"""

from __future__ import annotations

from typing import Any

from .domains import (
    _SEVERITY,
    DOMAINS,
    domain_weight,
    stale_after_days,
)
from .records import STATUSES, Row, org_chart

__all__ = [
    "department_report", "diff_matrices", "gaps", "query_rows",
    "summarize",
]

def summarize(rows: list[Row]) -> dict[str, Any]:
    by_status = {s: 0 for s in STATUSES}
    by_domain: dict[str, dict[str, Any]] = {}
    for row in rows:
        by_status[row.status] = by_status.get(row.status, 0) + 1
        bucket = by_domain.setdefault(
            row.domain,
            {"total": 0, "by_status": {s: 0 for s in STATUSES}})
        bucket["total"] += 1
        bucket["by_status"][row.status] = (
            bucket["by_status"].get(row.status, 0) + 1)
    for bucket in by_domain.values():
        total = bucket["total"] or 1
        bucket["verified_live_fraction"] = round(
            bucket["by_status"]["verified_live"] / total, 3)
        bucket["score"] = round(
            (bucket["by_status"]["verified_live"]
             + 0.5 * bucket["by_status"]["docs_verified"]) / total, 3)
    weakest = sorted(
        by_domain.items(),
        key=lambda kv: (kv[1]["score"],
                        -(kv[1]["by_status"]["unverified"]
                          + kv[1]["by_status"]["unknown"]),
                        kv[0]))
    return {
        "total": len(rows),
        "stale": sum(1 for r in rows if r.stale),
        "stale_after_days": stale_after_days(),
        "by_status": by_status,
        "by_domain": by_domain,
        "weakest_domains": [
            {"domain": domain, "score": bucket["score"],
             "total": bucket["total"],
             "verified_live": bucket["by_status"]["verified_live"],
             "docs_verified": bucket["by_status"]["docs_verified"],
             "unverified": bucket["by_status"]["unverified"],
             "unknown": bucket["by_status"]["unknown"]}
            for domain, bucket in weakest],
    }


def gaps(rows: list[Row], limit: int = 0, *,
         include_stale: bool = True) -> list[dict[str, Any]]:
    """Everything not freshly verified_live, worst first:
    stated-unverified before silence before docs-only before stale
    verified, weighted by domain risk."""
    if isinstance(limit, bool) or not isinstance(limit, int) \
            or limit < 0:
        raise ValueError(f"limit must be a non-negative int "
                         f"(0 = all), got {limit!r}")
    if not isinstance(include_stale, bool):
        raise ValueError(f"include_stale must be true or false, "
                         f"got {include_stale!r}")
    ranked = [r for r in rows if r.status != "verified_live"
              or (include_stale and r.stale)]

    def _severity(row: Row) -> int:
        if row.status == "verified_live":
            return 0  # stale: re-verify, lowest urgency
        return _SEVERITY.get(row.status, 0)

    def _weight(row: Row) -> int:
        return domain_weight(row.domain)

    ranked.sort(key=lambda r: (
        -_severity(r) * 10 - _weight(r), r.domain, r.name))
    out = []
    for rank, row in enumerate(ranked, start=1):
        entry = row.to_dict()
        entry["rank"] = rank
        entry["gap_reason"] = (
            f"stale verified_live in {row.domain} "
            f"(age {row.age_days}d > {stale_after_days()}d window; "
            f"re-verify)"
            if row.status == "verified_live" and row.stale else
            f"{row.status} in {row.domain} "
            f"(severity {_SEVERITY.get(row.status, 0)}, "
            f"domain weight {domain_weight(row.domain)})")
        out.append(entry)
    return out[:limit] if limit > 0 else out


def query_rows(rows: list[Row], *, domain: str = "", status: str = "",
               text: str = "", stale_only: bool = False,
               limit: int = 0, offset: int = 0) -> list[dict[str, Any]]:
    """Filter rows by domain/status/free text/staleness (the list
    surface every consumer otherwise re-implements one by one).
    Domain/status match case-insensitively; ``offset`` pages."""
    if isinstance(limit, bool) or not isinstance(limit, int) \
            or limit < 0:
        raise ValueError(f"limit must be a non-negative int "
                         f"(0 = all), got {limit!r}")
    if isinstance(offset, bool) or not isinstance(offset, int) \
            or offset < 0:
        raise ValueError(f"offset must be a non-negative int, "
                         f"got {offset!r}")
    for label, value in (("domain", domain), ("status", status),
                         ("text", text)):
        if value is not None and not isinstance(value, str):
            raise ValueError(f"{label} must be a string, "
                             f"got {value!r}")
    if not isinstance(stale_only, bool):
        raise ValueError(f"stale_only must be true or false, "
                         f"got {stale_only!r}")
    needle = (text or "").strip().lower()
    want_domain = (domain or "").strip().lower()
    want_status = (status or "").strip().lower()
    out = []
    for row in rows:
        if want_domain and row.domain.lower() != want_domain:
            continue
        if want_status and row.status.lower() != want_status:
            continue
        if stale_only and not row.stale:
            continue
        if needle and needle not in (
                f"{row.domain} {row.name} {row.evidence} "
                f"{row.how_to_verify} {row.risk}").lower():
            continue
        out.append(row.to_dict())
    if offset:
        out = out[offset:]
    return out[:limit] if limit > 0 else out


def diff_matrices(before: dict[str, Any],
                  after: dict[str, Any]) -> dict[str, Any]:
    """What changed between two build_matrix outputs: added,
    removed, status transitions (upgrades AND downgrades named)."""
    for label, matrix in (("before", before), ("after", after)):
        if not isinstance(matrix, dict):
            raise ValueError(f"{label} must be a matrix object, "
                             f"got {matrix!r}")
        if matrix.get("rows") is not None \
                and not isinstance(matrix.get("rows"), list):
            raise ValueError(f"{label}.rows must be a list")
    def _index(matrix: dict[str, Any]) -> dict[tuple, dict]:
        out: dict[tuple, dict] = {}
        for r in matrix.get("rows", []) or []:
            if isinstance(r, dict) and r.get("domain") \
                    and r.get("name"):
                out[(str(r["domain"]), str(r["name"]))] = r
        return out

    old, new = _index(before), _index(after)
    transitions = []
    evidence_changes = []
    for key in sorted(old.keys() & new.keys()):
        if old[key].get("status") != new[key].get("status"):
            transitions.append({
                "domain": key[0], "name": key[1],
                "was": old[key].get("status"),
                "now": new[key].get("status")})
        elif old[key].get("evidence") != new[key].get("evidence"):
            evidence_changes.append({
                "domain": key[0], "name": key[1],
                "status": new[key].get("status")})
    return {
        "added": [{"domain": k[0], "name": k[1],
                   "status": new[k].get("status")}
                  for k in sorted(new.keys() - old.keys())],
        "removed": [{"domain": k[0], "name": k[1],
                     "status": old[k].get("status")}
                    for k in sorted(old.keys() - new.keys())],
        "transitions": transitions,
        "evidence_changes": evidence_changes,
        "unchanged": sum(
            1 for k in old.keys() & new.keys()
            if old[k].get("status") == new[k].get("status")
            and old[k].get("evidence") == new[k].get("evidence")),
    }


def department_report(rows: list[Row], ledger: dict[str, Any],
                      qa: dict[str, Any],
                      gap_rows: list[dict[str, Any]]
                      ) -> list[dict[str, Any]]:
    """The org chart with this run's real workload per department —
    rows each intake specialist seeded, checks Records applied,
    rows Evidence QA audited and demoted, gaps Direction ranked."""
    report = org_chart()
    domains = list(DOMAINS) + sorted(
        {r.domain for r in rows} - set(DOMAINS))
    seeded = {domain: sum(1 for r in rows
                          if r.domain == domain and r.origin == "seed")
              for domain in domains}
    for dept in report:
        if dept["id"] == "intake":
            for specialist in dept["specialists"]:
                specialist["rows_seeded"] = seeded.get(
                    specialist["domain"], 0)
            dept["workload"] = {"rows_seeded": sum(seeded.values()),
                                "by_domain": seeded}
        elif dept["id"] == "records":
            dept["workload"] = {
                "ledger_path": ledger["path"],
                "recorded_checks": ledger["entries"],
                "ledger_error": ledger["error"],
                "rows_from_ledger": sum(
                    1 for r in rows if r.origin == "ledger")}
        elif dept["id"] == "evidence_qa":
            dept["workload"] = {"rows_checked": qa["checked"],
                                "violations": len(qa["violations"]),
                                "demoted": qa["demoted"]}
        elif dept["id"] == "direction":
            dept["workload"] = {
                "gaps_ranked": len(gap_rows),
                "next_up": (f"{gap_rows[0]['domain']}/"
                            f"{gap_rows[0]['name']}"
                            if gap_rows else None)}
    return report
