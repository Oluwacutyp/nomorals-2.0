"""Durable scheduler registrations + ticks for the legal subsystem.

Until this module, ``portfolio.ensure_schedule`` and
``regulatory.ensure_schedule`` had NO production caller — the daily
obligation check and regulatory scan never registered, so nothing
ever fired. They also only spoke the unified scheduler's async
``schedule_cron`` shape, while the partner runtime's live scheduler
is the durable one (``add(name, spec, "tool", {...}, routine=True)``
+ ``list_jobs()`` dicts, the shape every other organ registers with:
finance, backup, snapshot-prune, …).

Canonical only (wave 16 — the async ``schedule_cron`` seam is
retired), churn-free: a job that already matches name+spec is
returned untouched, a stale spec is replaced exactly once, and a
disabled job (``NM_LEGAL_*_JOB=off``) is removed rather than left
firing.  A non-canonical scheduler is refused honestly (``False``). The tick tools
(``__legal_portfolio_tick__`` / ``__legal_regulatory_tick__``,
registered in :mod:`nomorals.legal.tools`) run one check each and
publish through the Notifier only when something actually needs
attention — a quiet tick is silent and makes no network call (the
regulatory scan's live fetching stays its opt-in fetcher seam).
"""

from __future__ import annotations

import contextlib
from typing import Any, Callable

from ..core.logging_setup import get_logger
from . import limits
from .failures import record_failure

_log = get_logger(__name__)

__all__ = [
    "PORTFOLIO_JOB",
    "REGWATCH_JOB",
    "PORTFOLIO_TICK_TOOL",
    "REGWATCH_TICK_TOOL",
    "ensure_legal_jobs",
    "ensure_portfolio_job",
    "ensure_regwatch_job",
    "run_portfolio_tick_once",
    "run_regulatory_tick_once",
]

PORTFOLIO_JOB = "legal portfolio check"
REGWATCH_JOB = "legal regulatory check"
PORTFOLIO_TICK_TOOL = "__legal_portfolio_tick__"
REGWATCH_TICK_TOOL = "__legal_regulatory_tick__"


def _job_fields(job: Any) -> tuple[Any, Any, Any]:
    if isinstance(job, dict):
        return job.get("name"), job.get("spec"), job.get("id")
    return (getattr(job, "name", None), getattr(job, "spec", None),
            getattr(job, "id", None))


def _ensure_durable(scheduler: Any, name: str, spec: str, tool: str,
                    *, enabled: bool) -> dict[str, Any]:
    """Register/replace/remove one durable job. Churn-free by name."""
    existing = None
    for job in scheduler.list_jobs() or []:
        job_name, job_spec, job_id = _job_fields(job)
        if job_name == name:
            existing = (job, job_spec, job_id)
            break
    if not enabled:
        if existing is not None:
            with contextlib.suppress(Exception):
                scheduler.remove(existing[2])
            return {"name": name, "removed": True, "enabled": False}
        return {"name": name, "enabled": False}
    if existing is not None and existing[1] == spec:
        return {"name": name, "already_scheduled": True, "spec": spec}
    if existing is not None:
        with contextlib.suppress(Exception):
            scheduler.remove(existing[2])
    job = scheduler.add(name, spec, "tool",
                        {"tool": tool, "args": {}}, routine=True)
    job_id = job.get("id") if isinstance(job, dict) else getattr(job, "id", None)
    return {"name": name, "scheduled": True, "spec": spec, "job_id": job_id}




def _is_durable(scheduler: Any) -> bool:
    return callable(getattr(scheduler, "add", None)) and \
        callable(getattr(scheduler, "list_jobs", None))


def ensure_portfolio_job(scheduler: Any) -> Any:
    """Register the daily portfolio/obligation check. Never raises.

    Canonical scheduler → status dict; ``None``/non-canonical
    shapes return ``False`` (wave 16: no legacy seam).
    """
    if scheduler is None:
        return False
    try:
        if _is_durable(scheduler):
            return _ensure_durable(
                scheduler, PORTFOLIO_JOB, limits.portfolio_spec(),
                PORTFOLIO_TICK_TOOL,
                enabled=limits.portfolio_job_enabled())
        return False
    except Exception as exc:  # noqa: BLE001 — registration is best-effort
        record_failure("legal.jobs.ensure_portfolio_job", exc)
        _log.debug("legal portfolio job not registered", exc_info=True)
        return False


def ensure_regwatch_job(scheduler: Any) -> Any:
    """Register the daily regulatory scan. Never raises (see above)."""
    if scheduler is None:
        return False
    try:
        if _is_durable(scheduler):
            return _ensure_durable(
                scheduler, REGWATCH_JOB, limits.regwatch_spec(),
                REGWATCH_TICK_TOOL,
                enabled=limits.regwatch_job_enabled())
        return False
    except Exception:  # noqa: BLE001 — registration is best-effort
        # Regulatory ensure_schedule is a proven not-recording
        # handler (tests/test_legal_regulatory_failures.py).
        _log.debug("legal regulatory job not registered", exc_info=True)
        return False


def ensure_legal_jobs(scheduler: Any) -> list[dict[str, Any]]:
    """Register both legal jobs at boot. One status dict per job."""
    out: list[dict[str, Any]] = []
    for name, ensure in ((PORTFOLIO_JOB, ensure_portfolio_job),
                         (REGWATCH_JOB, ensure_regwatch_job)):
        result = ensure(scheduler)
        if isinstance(result, dict):
            out.append(result)
        else:
            out.append({"name": name, "scheduled": bool(result)})
    return out


# ── ticks (fired by the durable scheduler via the tick tools) ───────

def run_portfolio_tick_once(*, context: Any = None, notifier: Any = None,
                            portfolio: Any = None) -> dict[str, Any]:
    """One obligation check: publish due alerts, silent when quiet."""
    try:
        from .portfolio import check_all
        days = limits.portfolio_alert_days()
        # 0 = unlimited lookahead: every open obligation alerts.
        alerts = check_all(portfolio, days=days if days else 36500.0)
        if alerts and notifier is not None:
            notifier.publish(
                "legal", "⚖️ Contract obligations need attention",
                "\n".join(alerts),
                output_meta={"alerts": len(alerts)})
        return {"ok": True, "alerts": len(alerts), "days": days}
    except Exception as exc:  # noqa: BLE001 — one bad tick never kills the job
        record_failure("legal.jobs.run_portfolio_tick_once", exc)
        return {"ok": False, "error": f"legal portfolio tick failed: {exc}"}


def run_regulatory_tick_once(*, context: Any = None, notifier: Any = None,
                             store: Any = None,
                             fetcher: Callable[[str], list[dict]] | None = None,
                             ) -> dict[str, Any]:
    """One regulatory scan: publish new-item alerts, silent when quiet.

    Live fetching stays the regulatory module's opt-in ``fetcher``
    seam — with no fetcher wired the scan honestly reports zero new
    items rather than fabricating a check it did not run.
    """
    try:
        from .regulatory import check_all
        alerts = check_all(store, fetcher=fetcher)
        if alerts and notifier is not None:
            for alert in alerts:
                notifier.publish(
                    "legal", "⚖️ Regulatory change", alert,
                    output_meta={"alerts": len(alerts)})
        return {"ok": True, "alerts": len(alerts),
                "fetcher_wired": fetcher is not None}
    except Exception as exc:  # noqa: BLE001 — one bad tick never kills the job
        record_failure("legal.jobs.run_regulatory_tick_once", exc)
        return {"ok": False, "error": f"legal regulatory tick failed: {exc}"}
