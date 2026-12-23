"""Scheduler system for cron jobs, reminders, and event hooks.

THE canonical scheduler is the agent scheduler
(:mod:`nomorals.agents.scheduler` — ``schedule_jobs`` /
``schedule_runs``, claim fencing, persisted attempts, registrars),
reached through :class:`nomorals.scheduler.facade.SchedulerFacade`
(the single access point: chat ``/schedule``, brain tools, CLI
``nm schedule``). That is the ONE job store.

This package holds the shared pieces around it:

* :mod:`nomorals.scheduler.recurrence` — the calendar-grade cron /
  rrule engine every surface uses (validate / describe / next);
* :mod:`nomorals.scheduler.ensure` — the canonical registrar upsert
  (``ensure_job``) for boot registrars;
* :mod:`nomorals.scheduler.unified_scheduler` — the timing-store /
  views library (cron / interval / mission / organ-tick views over
  one ``next_run``); a view helper, not a production job store —
  nothing in production ticks it;
* :mod:`nomorals.scheduler.migration` — the one-way move of the
  retired legacy store's live rows onto the canonical engine.

.. deprecated:: scheduler-unification (games-classes slice 2)
   ``Scheduler`` / ``CronJob`` / ``Reminder`` / ``EventHook`` here are
   the RETIRED user scheduler (:mod:`nomorals.scheduler.scheduler`):
   its own tables and tick loop, superseded by the canonical engine.
   No production path constructs them any more (the context-less
   ``TriggerEngine`` builds an owned canonical scheduler).  They
   stay exported only for the legacy test files and external
   importers of the lazy package surface — deleting the module is
   blocked on retiring those dedicated tests (15+ files import it
   directly, incl. ``CronParser``) and on the boot migration of
   any live legacy rows.  New code must use the facade / agent
   scheduler.

For agent-internal task scheduling (routine words, progress
reporting), see :mod:`nomorals.agents.scheduler` — that IS the
canonical engine named above, not a second scheduler.

Usage (canonical):
    from nomorals.scheduler.facade import SchedulerFacade

    facade = SchedulerFacade(agent_scheduler=agent_scheduler,
                             backend="agent")
    facade.add_agent_job("goodnight", "22:00", "message",
                         {"text": "goodnight"})
"""

# Lazy package surface (PEP 562): importing a leaf submodule
# (scheduler.ensure / scheduler.recurrence) from low layers
# (storage L2, memory L3) must not drag in the async Scheduler,
# which imports storage.db — that was a circular import.
import importlib as _importlib
from typing import Any as _Any

_LAZY = {
    "Scheduler": ".scheduler", "CronJob": ".scheduler",
    "Reminder": ".scheduler", "EventHook": ".scheduler",
    "ScheduledTask": ".scheduler",
    "CronNeverMatchesError": ".recurrence", "CronSpec": ".recurrence",
    "CronTimezoneError": ".recurrence", "RRule": ".recurrence",
    "describe_cron": ".recurrence", "describe_rrule": ".recurrence",
    "inspect_cron": ".recurrence", "next_cron": ".recurrence",
    "next_n_cron": ".recurrence", "parse_cron": ".recurrence",
    "parse_natural_datetime": ".recurrence",
    "parse_natural_schedule": ".recurrence",
    "parse_rrule": ".recurrence", "parse_rrule_set": ".recurrence",
    "prev_cron": ".recurrence", "validate_cron": ".recurrence",
}

__all__ = sorted(_LAZY)


def __getattr__(name: str) -> _Any:
    mod_name = _LAZY.get(name)
    if mod_name is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    return getattr(_importlib.import_module(mod_name, __name__), name)


def __dir__() -> list[str]:
    return sorted(__all__)
