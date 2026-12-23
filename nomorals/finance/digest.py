"""Weekly finance digest — ONE composition, two callers.

AA-45 consolidation (2026-11-05): this module's legacy async-cron
registrar (``ensure_finance_digest_job`` below) carried its own
private copy of the digest composition (``_weekly_run``), while the
path that actually runs in production — the ``finance_digest`` tool,
registered by :mod:`nomorals.finance.jobs`' ``ensure_finance_jobs``
at partner boot — composed a richer digest in
:mod:`nomorals.finance.tools`.  Two compositions for one job is the
parallel-system defect: the legacy registrar was never called by any
runtime (grep evidence at consolidation time: zero production or
test references to ``ensure_finance_digest_job`` /
``FINANCE_WEEKLY_*``), and its composition had already drifted
behind the live one (bare safe-to-spend figure instead of the
income/recurring/spent breakdown, bills capped at 8, no savings-goal
pace flags).

The composition now lives here, once, as
:func:`compose_weekly_digest`.  The ``finance_digest`` tool delegates
to it, and the legacy cron registrar — kept for its
``ensure_email_triage_job``-pattern signature — is now a thin
delegating shim over :func:`nomorals.finance.jobs.ensure_finance_jobs`,
the registrar of record for the partner runtime.  There is exactly
one scheduling path for the digest; this module never registers a
second job that could drift from it.  On a scheduler that is not
the durable one (e.g. the async cron scheduler) the shim refuses
honestly instead of minting a duplicate job — the digest already
runs through ``ensure_finance_jobs`` on the durable scheduler.
"""

from __future__ import annotations

from typing import Any

from ..core.logging_setup import get_logger
from .budgets import (
    BudgetStore,
    budget_status,
    finance_paths,
    finance_store_path,
    month_key,
    overspend_alerts,
    weekly_digest,
)
from .ledger import Ledger, format_naira

_log = get_logger("nomorals.finance")

#: Retired async-cron identity for the digest job.  Kept so existing
#: imports keep working; the live job is ``"finance digest"`` on the
#: durable scheduler (see :func:`ensure_finance_digest_job`).
FINANCE_WEEKLY_TASK_ID = "finance.weekly_digest"
FINANCE_WEEKLY_CRON = "0 9 * * SUN"  # Sunday 09:00, local
FINANCE_WEEKLY_ACTION = "finance.weekly_digest"


def compose_weekly_digest(context: Any) -> dict[str, Any]:
    """Compose the weekly money digest and publish it via Notifier.

    The one canonical composition (moved verbatim from the live
    ``finance_digest`` tool): weekly digest, the overspend alert,
    safe-to-spend with its breakdown, upcoming bills, and
    savings-goal pace flags.  WS2 P7 adds the finance-goals section
    (:func:`_tracker_goals_section`) — absent when the owner has no
    active finance-class tracker goals.  Returns
    ``{"ok", "delivered", "text"}`` — ``delivered`` is False when
    the Notifier publish failed, never silently True.
    """
    from .goals import GoalStore, goal_progress
    from .insights import safe_to_spend, upcoming_bills

    settings = getattr(context, "settings", None)
    ledger_path, budgets_path = finance_paths(settings)
    ledger, budgets = Ledger(ledger_path), BudgetStore(budgets_path)
    text = weekly_digest(ledger, budgets)
    statuses = budget_status(ledger, budgets, month_key())
    over = [a for a in overspend_alerts(statuses)
            if a["level"] == "over"]
    if over:
        worst = over[0]
        text += (
            f"\n\n🚨 overspend alert: you've spent "
            f"{format_naira(worst['spent_kobo'])} on "
            f"{worst['category']} against a "
            f"{format_naira(worst['budgeted_kobo'])} budget "
            f"({worst['pct_used']:.0%} used)")
    # Safe-to-spend (Simplifi's number) rides along.
    safe = safe_to_spend(ledger)
    text += (f"\n\n💸 safe to spend: {format_naira(safe['safe_kobo'])} "
             f"(expected {format_naira(safe['expected_income_kobo'])}/mo "
             f"− {format_naira(safe['committed_recurring_kobo'])} "
             f"recurring − {format_naira(safe['spent_this_month_kobo'])} "
             f"spent)")
    # Upcoming bills (Rocket Money's core view) ride along.
    bills = upcoming_bills(ledger, days=14)
    if bills:
        text += "\n\n🧾 upcoming bills:"
        for b in bills:
            text += (f"\n  • {b.note_pattern} — "
                     f"{format_naira(b.amount_kobo)}")
    # Savings-goal pace flags ride along with the digest.
    off_pace = []
    for g in GoalStore(finance_store_path(settings, "goals.json")).list():
        if g.snoozed:
            continue
        p = goal_progress(g, ledger)
        if p.get("on_track") is False:
            off_pace.append(g.name)
    if off_pace:
        text += ("\n\n🎯 off pace on savings goals: "
                 + ", ".join(off_pace))
    # Finance-class tracker goals ride along with their readings
    # (WS2 P7) — "" (no section) when there are none.
    text += _tracker_goals_section(context)
    try:
        from ..agents.notifier import Notifier

        Notifier(context).publish(
            "finance_digest", "weekly money digest", text)
        delivered = True
    except Exception:  # noqa: BLE001 — publish failure is reported, not hidden
        delivered = False
    return {"ok": True, "delivered": delivered, "text": text}


def _tracker_goals_section(context: Any) -> str:
    """The digest's finance-goals section (WS2 P7).

    Active :class:`~nomorals.goals.GoalTracker` goals filed under
    the ``finance`` class — the class registry's goals, distinct
    from the GoalStore savings goals flagged above — each with its
    class reading rendered through the goals surface's own label
    (``62% (measured · savings ledger)`` / ``40% (self-reported)``)
    so the digest can never dress a manual % up as a measured one.
    Returns "" — no section — when the context carries no db or
    the owner has no active finance goals.

    Contained like the briefing's goal-classes provider: a tracker
    problem logs and reads as no section; the digest never breaks
    on its goals page.
    """
    try:
        db = getattr(context, "db", None)
        if db is None:
            return ""
        from ..goals import GoalTracker
        from ..goals.surface import OWNER_USER_ID, progress_label, run_sync

        tracker = GoalTracker(db)
        goals = run_sync(tracker.list_goals(
            OWNER_USER_ID, status="active", goal_class="finance"))
        if not goals:
            return ""
        lines = ["\n\n🎯 finance goals:"]
        for goal in goals:
            lines.append(
                f"\n  • {goal.title} — "
                f"{progress_label(tracker.class_progress(goal))}")
        return "".join(lines)
    except Exception as exc:  # noqa: BLE001 - contained, see docstring
        _log.warning("finance digest goals section skipped: %s", exc)
        return ""


async def ensure_finance_digest_job(scheduler: Any, context: Any) -> bool:
    """Register the weekly finance digest — by delegating, not duplicating.

    The digest's one scheduling path is
    :func:`nomorals.finance.jobs.ensure_finance_jobs` (canonical
    agent scheduler, job ``"finance digest"``, tool
    ``finance_digest``, registered there via ``ensure_job`` upsert,
    composing via :func:`compose_weekly_digest`).  This registrar is
    a compatibility shim over it: given the canonical scheduler it
    delegates and reports whether the digest job is (now) scheduled;
    given anything else (e.g. the async cron scheduler) it returns
    False and logs why instead of minting a second job that could
    drift from — or double-fire against — the live one.

    The ``context`` argument is accepted for signature compatibility
    with the other ``ensure_*_job`` registrars; the delegated path
    does not need it.
    """
    from ..scheduler.ensure import is_canonical_scheduler

    if is_canonical_scheduler(scheduler):
        from .jobs import FINANCE_DIGEST_JOB, ensure_finance_jobs

        try:
            results = ensure_finance_jobs(scheduler)
        except Exception as exc:  # noqa: BLE001
            _log.warning("finance digest: delegation failed: %s", exc)
            return False
        for result in results:
            if result.get("name") == FINANCE_DIGEST_JOB and (
                    result.get("scheduled") or result.get("already_scheduled")):
                return True
        return False
    _log.info(
        "finance weekly digest: not registered on %s — the digest "
        "runs through ensure_finance_jobs on the durable scheduler",
        type(scheduler).__name__)
    return False


__all__ = [
    'FINANCE_WEEKLY_TASK_ID',
    'FINANCE_WEEKLY_CRON',
    'FINANCE_WEEKLY_ACTION',
    'compose_weekly_digest',
    'ensure_finance_digest_job',
]
