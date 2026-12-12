"""Honest status surface for the legal subsystem.

One place that says what is actually true right now: how many
contracts/obligations/watches are stored, whether the two daily jobs
are registered (when a scheduler is handed in — otherwise it says so
instead of guessing), how many failures the ledger holds, and the
live caps. Every count is read from the real stores; a store that
cannot be read reports its error, never a fabricated zero.
"""

from __future__ import annotations

from typing import Any

from . import limits
from .contracts import DISCLAIMER
from .failures import failure_count, recent_failures

__all__ = ["legal_status", "format_status"]


def _count(fn: Any) -> Any:
    try:
        return len(fn())
    except Exception as exc:  # noqa: BLE001 — report, never fabricate
        return f"unreadable ({type(exc).__name__}: {exc})"


def legal_status(*, scheduler: Any = None, portfolio: Any = None,
                 regwatch: Any = None) -> dict[str, Any]:
    """Live legal status as data (brain tool + chat share this)."""
    if portfolio is None:
        from .portfolio import ContractPortfolio
        portfolio = ContractPortfolio()
    if regwatch is None:
        from .regulatory import RegulatoryWatch
        regwatch = RegulatoryWatch()
    jobs: dict[str, Any] = {}
    if scheduler is not None:
        try:
            from .jobs import PORTFOLIO_JOB, REGWATCH_JOB, _job_fields
            have = {}
            for job in scheduler.list_jobs() or []:
                name, spec, _ = _job_fields(job)
                have[name] = spec
            for name in (PORTFOLIO_JOB, REGWATCH_JOB):
                jobs[name] = ({"registered": True, "spec": have[name]}
                              if name in have
                              else {"registered": False})
        except Exception as exc:  # noqa: BLE001
            jobs = {"error": f"{type(exc).__name__}: {exc}"}
    else:
        jobs = {"registered": "unknown — no scheduler handed to status"}
    return {
        "contracts": _count(portfolio.list_contracts),
        "open_obligations": _count(lambda: portfolio.obligations()),
        "unconfirmed_obligations": _count(
            portfolio.unconfirmed_obligations),
        "sla_breaches": _count(portfolio.sla_breaches),
        "regulator_watches": _count(regwatch.list_watches),
        "failures_total": failure_count(),
        "failures_recent": [
            {"site": f.site, "error": f"{f.exc_type}: {f.message}"}
            for f in recent_failures(5)],
        "jobs": jobs,
        "caps": limits.caps(),
        "disclaimer": DISCLAIMER,
    }


def format_status(*, scheduler: Any = None, portfolio: Any = None,
                  regwatch: Any = None) -> str:
    """Designed status block; each command on its own copyable line."""
    s = legal_status(scheduler=scheduler, portfolio=portfolio,
                     regwatch=regwatch)
    lines = [
        "⚖️ Legal — status (information, never legal advice)",
        "─" * 44,
        f"  Contracts tracked: {s['contracts']}",
        f"  Open obligations: {s['open_obligations']}",
        f"  Dates awaiting confirmation: {s['unconfirmed_obligations']}",
        f"  SLA breaches recorded: {s['sla_breaches']}",
        f"  Regulator watches: {s['regulator_watches']}",
        f"  Failures recorded: {s['failures_total']}",
    ]
    jobs = s["jobs"]
    if isinstance(jobs, dict) and "registered" in jobs and \
            isinstance(jobs["registered"], str):
        lines.append(f"  Daily jobs: {jobs['registered']}")
    elif isinstance(jobs, dict) and "error" in jobs:
        lines.append(f"  Daily jobs: unreadable ({jobs['error']})")
    else:
        for name, info in jobs.items():
            state = (f"registered ({info['spec']})"
                     if info.get("registered") else "NOT registered")
            lines.append(f"  Job {name}: {state}")
    for failure in s["failures_recent"]:
        lines.append(f"  ⚠️ {failure['site']}: {failure['error']}")
    lines += [
        "─" * 44,
        "Next steps — tap to copy each command on its own:",
        "/legal portfolio",
        "/legal regulatory list",
        "/legal caps",
        "/legal citations",
        "",
        DISCLAIMER,
    ]
    return "\n".join(lines)
