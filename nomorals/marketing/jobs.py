"""Durable scheduler registrations + tick handlers for marketing.

Census #14 finding: ``aeo.ensure_weekly`` and
``guardrails.ensure_schedule`` had NO production caller, and both
spoke only the legacy async ``schedule_cron`` scheduler — not the
durable scheduler (``agents/scheduler``: ``add``/``list_jobs``/
``remove``, tool payloads) the partner runtime actually holds and
fires. The weekly AEO check and the daily guardrail evaluation
therefore never ran. The send queue likewise only drained when the
owner typed ``/send process`` (``SEND_CRON_ACTION`` was defined and
never registered anywhere).

This module is the one registrar + tick home, following the
``reviews/jobs.py`` / ``social/jobs.py`` pattern:

* ``ensure_marketing_jobs(scheduler)`` — the single boot call for the
  coordinator. Registers three jobs, idempotent and churn-free
  (identical name+spec already present -> untouched; stale spec ->
  removed and re-added exactly once):
    - ``marketing aeo weekly``      cron Mon 09:00 (NM_MARKETING_AEO_SPEC)
    - ``marketing guardrails daily`` cron 06:00    (NM_MARKETING_GUARDRAILS_SPEC)
    - ``marketing send drain``      every 15m      (NM_MARKETING_SEND_DRAIN_SPEC)
  Job payloads are tool calls (``__marketing_*_tick__``) registered
  by ``marketing/tools.py`` alongside the ``marketing`` brain tool.
* Canonical only (wave 16): the legacy async ``schedule_cron``
  seam is retired; a non-canonical scheduler is refused honestly
  in the status dict instead of registering on a retired store.
* Tick handlers never raise and never fabricate: no AEO brand
  configured -> honest skip; no send backend configured -> queue
  waits untouched; guardrails evaluate over recorded metric
  snapshots and report actions as not-executed when no ad-platform
  executor is wired.
"""

from __future__ import annotations

import contextlib
from typing import Any

from .failures import record_failure
from .limits import env_str

__all__ = [
    "AEO_JOB", "GUARDRAILS_JOB", "SEND_DRAIN_JOB",
    "AEO_TICK_TOOL", "GUARDRAILS_TICK_TOOL", "SEND_DRAIN_TICK_TOOL",
    "ensure_marketing_jobs", "ensure_aeo_job", "ensure_guardrails_job",
    "ensure_send_drain_job",
    "run_aeo_tick_once", "run_guardrails_tick_once",
    "run_send_drain_tick_once",
]

AEO_JOB = "marketing aeo weekly"
GUARDRAILS_JOB = "marketing guardrails daily"
SEND_DRAIN_JOB = "marketing send drain"

AEO_TICK_TOOL = "__marketing_aeo_tick__"
GUARDRAILS_TICK_TOOL = "__marketing_guardrails_tick__"
SEND_DRAIN_TICK_TOOL = "__marketing_send_drain_tick__"


def _job_defs() -> tuple[dict[str, Any], ...]:
    return (
        {
            "name": AEO_JOB,
            "spec": env_str("NM_MARKETING_AEO_SPEC", "cron 0 9 * * MON"),
            "tool": AEO_TICK_TOOL,
            "routine": False,  # the weekly report is the point
            "site": "aeo.ensure_weekly",
        },
        {
            "name": GUARDRAILS_JOB,
            "spec": env_str("NM_MARKETING_GUARDRAILS_SPEC", "cron 0 6 * * *"),
            "tool": GUARDRAILS_TICK_TOOL,
            "routine": True,
            "site": "guardrails.ensure_schedule",
        },
        {
            "name": SEND_DRAIN_JOB,
            "spec": env_str("NM_MARKETING_SEND_DRAIN_SPEC", "every 15m"),
            "tool": SEND_DRAIN_TICK_TOOL,
            "routine": True,
            "site": "send.ensure_drain",
        },
    )


def _field(job: Any, key: str) -> Any:
    if isinstance(job, dict):
        return job.get(key)
    return getattr(job, key, None)


def _ensure_one(scheduler: Any, job: dict[str, Any]) -> dict[str, Any]:
    """Register one job churn-free on the canonical scheduler."""
    out: dict[str, Any] = {"name": job["name"], "spec": job["spec"],
                           "ok": False, "already_scheduled": False,
                           "scheduled": False, "replaced": False,
                           "error": ""}
    if scheduler is None:
        out["error"] = "no scheduler"
        return out
    site = job["site"]
    try:
        if callable(getattr(scheduler, "add", None)):
            # Durable scheduler (agents/scheduler): dict jobs whose
            # spec reads back in canonical form ('cron ...'), which
            # is NOT the declared text when the declaration is a
            # bare cron expression or an env override in another
            # spelling. Slice 43: a plain == here churned the job
            # on every boot (remove + re-add under a new id).
            # Compare canonically — the same equivalence the
            # scheduler's own ensure_job uses.
            from ..scheduler.ensure import specs_equivalent

            try:
                existing_jobs = scheduler.list_jobs() or []
            except Exception as exc:  # noqa: BLE001 - still schedule
                record_failure(f"{site}._ensure.list_jobs", exc)
                existing_jobs = []
            for existing in existing_jobs:
                if _field(existing, "name") != job["name"]:
                    continue
                # No kind hint: list_jobs() specs are self-describing
                # ("cron 0 6 * * *", "every 900s"), so the canonical
                # parse reads them on its own. (Passing the stored
                # kind as well would double-count the prefix — the
                # kind branch treats the text as a bare detail.)
                if specs_equivalent(_field(existing, "spec"),
                                    job["spec"]):
                    out.update(ok=True, already_scheduled=True,
                               job_id=_field(existing, "id"))
                    return out
                with contextlib.suppress(Exception):
                    scheduler.remove(_field(existing, "id"))
                out["replaced"] = True
                break
            added = scheduler.add(
                job["name"], job["spec"], "tool",
                {"tool": job["tool"], "args": {}},
                routine=job["routine"])
            out.update(ok=True, scheduled=True,
                       job_id=_field(added, "id"))
            return out
        out["error"] = ("non-canonical scheduler refused — marketing "
                        "jobs live on the canonical agent scheduler")
        return out
    except Exception as exc:  # noqa: BLE001 - registrar never raises
        record_failure(f"{site}._ensure", exc)
        out["error"] = f"{type(exc).__name__}: {exc}"
        return out




def ensure_aeo_job(scheduler: Any) -> dict[str, Any]:
    return _ensure_one(scheduler, _job_defs()[0])


def ensure_guardrails_job(scheduler: Any) -> dict[str, Any]:
    return _ensure_one(scheduler, _job_defs()[1])


def ensure_send_drain_job(scheduler: Any) -> dict[str, Any]:
    return _ensure_one(scheduler, _job_defs()[2])


def ensure_marketing_jobs(scheduler: Any) -> list[dict[str, Any]]:
    """The single boot call: register all marketing jobs.

    Idempotent and churn-free; one status dict per job; never raises.
    """
    return [_ensure_one(scheduler, job) for job in _job_defs()]


# ── tick handlers ─────────────────────────────────────────────────────

def run_aeo_tick_once(*, tracker: Any = None,
                      brand: str = "") -> dict[str, Any]:
    """Weekly AEO tick. Never raises, never fabricates a brand/run."""
    try:
        brand = (brand or env_str("NM_MARKETING_AEO_BRAND")).strip()
        if not brand:
            return {"ok": True, "skipped":
                    "no brand configured (set NM_MARKETING_AEO_BRAND)",
                    "brand": "", "share": None}
        if tracker is None:
            from .aeo import AEOTracker
            tracker = AEOTracker()
        prompts = [p.strip() for p in
                   env_str("NM_MARKETING_AEO_PROMPTS").split(";")
                   if p.strip()] or None
        report = tracker.track_visibility(brand, prompts)
        return {"ok": True, "skipped": "", "brand": report.brand,
                "share": report.share, "pairs": report.total_pairs,
                "confirmed": len(report.confirmed_pairs),
                "gaps": list(report.gaps or [])}
    except Exception as exc:  # noqa: BLE001 - tick must never raise
        record_failure("marketing.jobs.run_aeo_tick_once", exc)
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def run_guardrails_tick_once(*, store: Any = None,
                             metrics_fn: Any = None,
                             executor_fn: Any = None) -> dict[str, Any]:
    """Daily guardrail tick over recorded metric snapshots.

    With no executor wired, fired actions are reported honestly as
    not-executed (see guardrails.evaluate). Never raises.
    """
    try:
        if store is None:
            from .guardrails import GuardrailStore
            store = GuardrailStore()
        from .guardrails import evaluate, recorded_metrics_fn
        rules = store.list_rules(active_only=True)
        if not rules:
            return {"ok": True, "skipped": "no active guardrails",
                    "fired": []}
        fired = evaluate(store, metrics_fn or recorded_metrics_fn(store),
                         executor_fn)
        return {"ok": True, "skipped": "", "rules": len(rules),
                "fired": [{"rule_id": f.rule_id, "adset_id": f.adset_id,
                           "action": f.action, "ok": f.ok,
                           "reason": f.reason} for f in fired]}
    except Exception as exc:  # noqa: BLE001
        record_failure("marketing.jobs.run_guardrails_tick_once", exc)
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}",
                "fired": []}


def run_send_drain_tick_once(*, engine: Any = None) -> dict[str, Any]:
    """Send-queue drain tick. Refuses honestly with no real backend:
    the queue waits untouched instead of burning attempts or
    fake-sending through the mock. Never raises."""
    try:
        if engine is None:
            from .send import get_engine
            engine = get_engine()
        queued = engine.queue_depth()
        ready = [b for b in engine.provider_backend_status()
                 if b["configured"] and b["enabled"]]
        if queued and not ready:
            return {"ok": True, "skipped":
                    "no send backend configured — queue waiting",
                    "queued": queued,
                    "providers": engine.provider_backend_status()}
        stats = engine.process()
        return {"ok": True, "skipped": "", "queued_before": queued,
                "stats": stats, "queued_after": engine.queue_depth()}
    except Exception as exc:  # noqa: BLE001
        record_failure("marketing.jobs.run_send_drain_tick_once", exc)
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
