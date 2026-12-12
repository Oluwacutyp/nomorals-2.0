"""Scheduler system for cron jobs, reminders, and event hooks.

This is the user-facing scheduler API. For agent-internal task scheduling,
see nomorals.agents.scheduler.

Supports:
- One-time scheduled tasks
- Recurring cron jobs (minute, hourly, daily, weekly, monthly)
- Event hooks (fire when data arrives)
- Reminders with open/close lifecycle
- Goal-owned crons (check-ins, nudges)

Usage:
    from nomorals.scheduler import Scheduler, CronJob, Reminder
    
    scheduler = Scheduler(db)
    
    # One-time task
    await scheduler.schedule_once(
        task_id="send_report",
        run_at=datetime(2026, 9, 30, 14, 0),
        action="send_email",
        parameters={"to": "boss@company.com", "subject": "Weekly Report"},
    )
    
    # Recurring cron
    await scheduler.schedule_cron(
        task_id="daily_standup",
        cron_expr="0 9 * * MON-FRI",  # 9am weekdays
        action="send_reminder",
        parameters={"message": "Daily standup in 15 minutes"},
    )
    
    # Reminder with lifecycle
    reminder = await scheduler.create_reminder(
        text="Call mom",
        due_at=datetime(2026, 9, 29, 18, 0),
        user_id="user123",
    )
    
    # Later: mark complete
    await scheduler.complete_reminder(reminder.reminder_id)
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
