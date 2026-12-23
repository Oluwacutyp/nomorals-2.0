"""Verification evidence-QA department: the quality bar.

Audits every row after intake and records have had their say; a
verified mark without evidence (or, for live, without a stated
parseable non-future date) is demoted to ``unknown`` and the
demotion is reported, never silent. Duplicate rows, unregistered
domains and source-citation-only "evidence" are named.
Freshness stamps age/stale against the owner's stale window.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from .domains import registered_domains, stale_after_days
from .records import STATUSES, Row

__all__ = ["parse_date", "run_evidence_qa"]

def _parse_date(raw: str) -> date | None:
    """ISO date or datetime -> date; None when unparseable."""
    text = str(raw or "").strip()
    if not text:
        return None
    # Month/year precision is a stated date in the seed sources
    # ("2026-10"); read it as the start of that period.
    if len(text) == 7 and text[4] == "-":
        text += "-01"
    elif len(text) == 4 and text.isdigit():
        text += "-01-01"
    try:
        return date.fromisoformat(text[:10])
    except ValueError:
        return None


def run_evidence_qa(rows: list[Row]) -> dict[str, Any]:
    """Evidence QA department: audit every row, demote loudly.

    A verified mark that cannot show its evidence does not ship:
    ``verified_live`` without evidence or a stated last-verified
    date, and ``docs_verified`` without evidence, are demoted to
    ``unknown`` with the reason appended to the row's evidence.
    Statuses outside the charter are demoted the same way, and a
    last-verified date on an unverified/unknown row is cleared.
    Mutates ``rows`` in place; returns the QA report.
    """
    violations: list[dict[str, Any]] = []
    known_domains = set(registered_domains())
    window = stale_after_days()
    today = date.today()
    seen_keys: set[tuple[str, str]] = set()
    for row in rows:
        problems: list[str] = []
        key = (row.domain, row.name)
        if key in seen_keys:
            problems.append("duplicate row for this capability")
        seen_keys.add(key)
        if row.domain not in known_domains:
            problems.append(
                f"domain {row.domain!r} is not registered")
        problem = ""
        if row.status not in STATUSES:
            problem = f"status {row.status!r} is not in the charter"
        elif row.status == "verified_live" and (
                not row.evidence.strip()
                or row.evidence.strip().startswith("[source:")):
            problem = ("verified_live without evidence beyond a "
                       "source citation")
        elif row.status == "verified_live" and not row.last_verified:
            problem = "verified_live without a stated last-verified date"
        elif row.status == "docs_verified" and (
                not row.evidence.strip()
                or row.evidence.strip().startswith("[source:")):
            problem = ("docs_verified without evidence beyond a "
                       "source citation")
        elif row.status in ("verified_live", "docs_verified") \
                and row.last_verified:
            parsed = _parse_date(row.last_verified)
            if parsed is None:
                problem = (f"last-verified date "
                           f"{row.last_verified!r} is unparseable")
            elif parsed > today:
                problem = (f"last-verified date "
                           f"{row.last_verified!r} is in the future")
        if problem:
            problems.append(problem)
        if problems:
            problem = "; ".join(problems)
            demote = bool(problem) and (
                row.status in ("verified_live", "docs_verified")
                or row.status not in STATUSES) \
                and not (len(problems) == 1 and (
                    "duplicate row" in problem
                    or "not registered" in problem))
            violations.append({
                "domain": row.domain, "name": row.name,
                "was": row.status,
                "now": "unknown" if demote else row.status,
                "problem": problem})
            if demote:
                row.evidence = (
                    f"{row.evidence} [Evidence QA demoted "
                    f"{row.status} -> unknown: {problem}]").strip()
                row.status = "unknown"
                row.last_verified = ""
        # Freshness: stamp age/stale on every dated verified row.
        parsed = _parse_date(row.last_verified) \
            if row.last_verified else None
        row.age_days = (today - parsed).days if parsed else None
        row.stale = bool(
            window and row.status in ("verified_live", "docs_verified")
            and row.age_days is not None and row.age_days > window)
        if row.status in ("unverified", "unknown") \
                and row.last_verified:
            violations.append({
                "domain": row.domain, "name": row.name,
                "was": row.status, "now": row.status,
                "problem": (f"{row.status} row carried a "
                            f"last-verified date "
                            f"({row.last_verified}); cleared")})
            row.last_verified = ""
            row.age_days = None
            row.stale = False
    return {"checked": len(rows), "violations": violations,
            "demoted": sum(1 for v in violations
                           if v["now"] != v["was"])}


#: Public name for the date parser.
parse_date = _parse_date
