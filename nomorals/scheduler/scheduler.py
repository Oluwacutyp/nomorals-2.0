"""Scheduler implementation with cron, reminders, and event hooks.

.. deprecated:: scheduler-unification (games-classes slice 2)
   This is the RETIRED user scheduler — its own tables
   (``scheduled_tasks`` / ``cron_jobs`` / ``reminders`` /
   ``event_hooks``) and its own tick loop. The ONE scheduler is the
   canonical agent scheduler (:mod:`nomorals.agents.scheduler`,
   ``schedule_jobs`` / ``schedule_runs``), reached through
   :class:`nomorals.scheduler.facade.SchedulerFacade`. New code must
   not construct this class; :func:`nomorals.scheduler.migration.migrate_legacy_jobs`
   moves its live rows onto the canonical engine (run at boot and via
   ``nm schedule migrate``). No production caller remains (the
   context-less ``TriggerEngine`` now builds an owned canonical
   scheduler); this module stays only until its dedicated legacy
   test files (15+ direct importers) are retired and live-row
   migration is proven empty in the wild — deleting it today would
   break those tests and the lazy package exports, so it is kept,
   parallelised on the shared priority lanes (profile-aware width,
   ``_legacy_scheduler_width``), and constructing :class:`Scheduler`
   emits a ``DeprecationWarning``.

Production-grade scheduler with:
- Persistent SQLite storage (+ per-execution history with retention)
- Calendar-grade cron (L/LW/nW/n#k/nL/?, day names, month names) and RFC 5545 RRULE
- Timezone-aware scheduling (IANA zones, DST-safe)
- Missed-fire policies (fire_now / skip) with staleness bounds + startup catch-up
- Overlap protection, explicit-bound abandonment (never a default
  wall-clock cap; abandoned is never failed), retries with backoff,
  dead-lettering after max failures
- Background worker thread
- Event hooks with predicate operators (eq/gt/lt/contains/in/regex/…)
- Reminder lifecycle (open/closed/snoozed/missed)
- Goal-owned scheduled tasks
- Observability: health() snapshot + listener events
  (fired/failed/missed/dead/deferred)
- Resource-aware execution: heavy tasks are deferred (not dropped) while the
  machine is under pressure, light tasks always run.  The resource advisor is
  injected (dependency injection, never an upward import) — see
  :class:`ResourceAdvisor`.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import random
import re
import sys
import threading
import time
import traceback
import warnings
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Any, Protocol

from ..core.ids import new_id
from ..core.logging_setup import get_logger
from ..storage.db import Database
from .failures import record_failure
from .recurrence import (
    CronSpec,
)
from .recurrence import (
    describe_cron as _describe_cron,
)
from .recurrence import (
    describe_rrule as _describe_rrule,
)
from .recurrence import (
    next_cron as _rec_next_cron,
)
from .recurrence import (
    parse_natural_datetime as _parse_natural_datetime,
)
from .recurrence import (
    parse_natural_schedule as _parse_natural_schedule,
)
from .recurrence import (
    parse_rrule as _rec_parse_rrule,
)
from .recurrence import (
    validate_cron as _validate_cron,
)

__all__ = [
    "Scheduler",
    "CronJob",
    "Reminder",
    "EventHook",
    "ScheduledTask",
    "TaskStatus",
    "ResourceAdvisor",
    "HEAVY_WEIGHT_THRESHOLD",
    "MISSED_FIRE_POLICIES",
    "OVERLAP_POLICIES",
    "MissingHandlerError",
    "CorruptTaskError",
    "CONDITION_OPS",
]

#: Missed-fire policies for user-facing tasks.
MISSED_FIRE_POLICIES = frozenset({"fire_now", "skip"})
#: Overlap policies for user-facing tasks.
OVERLAP_POLICIES = frozenset({"concurrent", "skip", "queue"})
#: Predicate operators for event-hook conditions.
CONDITION_OPS = frozenset({
    "eq", "ne", "gt", "gte", "lt", "lte",
    "contains", "icontains", "in", "nin",
    "startswith", "endswith", "regex",
})

_log = get_logger(__name__)


class MissingHandlerError(RuntimeError):
    """No handler registered for an action (park, don't burn retries)."""


class JobAbandonedError(RuntimeError):
    """The scheduler gave up on a run at its explicit timeout bound.

    Doctrine: a job is never abandoned merely for running past a
    fixed timeout — by default there is no cap and jobs run and
    finish.  When an owner-set ``timeout_s`` bound does expire, the
    run is ABANDONED, never FAILED: the job didn't fail, the system
    gave up on it.  Abandonment never increments the failure streak
    and never dead-letters.
    """


class CorruptTaskError(ValueError):
    """A stored row cannot be parsed (quarantine that task only)."""


def _safe_params(row: dict[str, Any]) -> dict[str, Any]:
    try:
        params = json.loads(row.get("parameters") or "{}")
    except (ValueError, TypeError):
        return {}
    return params if isinstance(params, dict) else {}


def _task_status(value: Any) -> TaskStatus:
    try:
        return TaskStatus(value or "pending")
    except ValueError:
        return TaskStatus.QUARANTINED


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "") or default)
    except ValueError:
        return default


def _legacy_scheduler_width(settings: Any = None,
                            tune: Any = None) -> int:
    """Profile-sized firing width for the retired scheduler.

    Same resolution as the canonical engine: env override →
    runtune sizing envelope (live signals, getattr-defensive) →
    build_tune(settings) → detected profile.  Floor 2 everywhere:
    reminders ride the interactive lane, background firings age —
    small machines schedule narrower, never serially, and keep the
    full department.
    """
    for env_name in ("NM_USER_SCHEDULER_MAX_CONCURRENT",
                     "NM_SCHEDULER_MAX_CONCURRENT"):
        env = os.environ.get(env_name, "").strip()
        if env:
            try:
                return max(1, int(float(env)))
            except ValueError:
                pass
    if tune is None and settings is not None:
        try:
            from ..core.runtune import build_tune
            tune = build_tune(settings)
        except Exception:  # noqa: BLE001 - sizing never gates work
            tune = None
    sizing = getattr(tune, "sizing", None)
    exact = getattr(sizing, "scheduler_concurrency", None)
    if isinstance(exact, (int, float)) and exact > 0:
        return max(1, int(exact))
    for name in ("sizing_envelope", "envelope", "lane_widths",
                 "concurrency_envelope", "widths", "sizing"):
        val = getattr(tune, name, None) if tune is not None else None
        if val is None:
            continue
        try:
            cand = val() if callable(val) else val
        except Exception:  # noqa: BLE001
            continue
        if isinstance(cand, dict):
            scale = cand.get("scale", cand.get("pressure_scale"))
            for key in ("scheduler_concurrency", "scheduler",
                        "jobs", "schedule"):
                width = cand.get(key)
                if isinstance(width, dict):
                    width = (width.get("width")
                             or width.get("max_concurrent")
                             or width.get("concurrency"))
                if isinstance(width, (int, float)) and width > 0:
                    width = int(width)
                    if isinstance(scale, (int, float)) and 0 < scale < 1:
                        width = max(2, round(width * float(scale)))
                    return max(2, min(64, width))
    kind = str(getattr(getattr(tune, "profile", None), "kind", "")
               or "").lower()
    threads = int(getattr(tune, "threads", 0) or 0)
    if not kind:
        try:
            from ..core.profile import resolve_profile
            prof = resolve_profile(
                os.environ.get("NM_PROFILE", "").strip())
            kind = str(getattr(prof, "kind", "") or "pc").lower()
            threads = threads or max(
                2, int(getattr(prof, "cpu", 0) or 0) * 2)
        except Exception:  # noqa: BLE001
            kind = "pc"
    # Fallback mirrors runtune SizingEnvelope bases.
    base, base_threads = {
        "embedded": (2, 2), "termux": (2, 4), "mobile": (2, 4),
        "vps": (8, 8), "pc": (12, 16), "workstation": (24, 32),
        "laptop": (12, 16),
    }.get(kind, (12, 16))
    width = round(base * threads / base_threads) if threads else base
    return max(2, min(64, width))


#: Metadata ``weight`` at or above this value marks a task as heavy.
#: Heavy tasks are deferred (skipped for the tick, retried later) while the
#: resource advisory reports pressure.  Default task weight is light.
HEAVY_WEIGHT_THRESHOLD = 1.0


class ResourceAdvisor(Protocol):
    """The resource-advisory interface the scheduler needs.

    Duck-typed: ``nomorals.os.resources.ResourceManager`` satisfies this
    protocol, and is injected by the caller (L7 entry points) — the
    scheduler (L4) must never import ``nomorals.os`` (L6) itself.
    """

    def consult(self, mission: Any = None) -> dict[str, Any]:
        """Advisory consult -> ``{ok, throttled, reasons, pressure, sample}``."""
        ...


class TaskStatus(str, Enum):
    """Status of a scheduled task."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    SNOOZED = "snoozed"
    MISSED = "missed"      # due firing went stale past its staleness bound
    DEAD = "dead"          # retries exhausted — dead-lettered, needs a human
    PAUSED = "paused"      # suspended by the owner; resumes on demand
    PARKED = "parked"      # handler missing; revives when it registers
    QUARANTINED = "quarantined"  # corrupt row; needs repair + revive


@dataclass
class ScheduledTask:
    """Base class for all scheduled items."""

    task_id: str
    task_type: str = ""  # cron, reminder, event_hook, one_time (set by subclass __post_init__)
    action: str = ""
    parameters: dict[str, Any] = field(default_factory=dict)
    status: TaskStatus = TaskStatus.PENDING
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize to dict."""
        return {
            "task_id": self.task_id,
            "task_type": self.task_type,
            "action": self.action,
            "parameters": self.parameters,
            "status": self.status.value,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "metadata": self.metadata,
        }


@dataclass
class CronJob(ScheduledTask):
    """A recurring cron job."""

    cron_expr: str = ""  # e.g., "0 9 * * MON-FRI"
    next_run: float = 0.0
    last_run: float | None = None
    run_count: int = 0
    max_runs: int | None = None  # None = unlimited
    goal_id: str | None = None  # If owned by a goal

    def __post_init__(self):
        self.task_type = "cron"


@dataclass
class Reminder(ScheduledTask):
    """A reminder with lifecycle."""

    text: str = ""
    due_at: float = 0.0
    user_id: str = ""
    snooze_count: int = 0
    completed_at: float | None = None

    def __post_init__(self):
        self.task_type = "reminder"

    def is_overdue(self) -> bool:
        """Check if reminder is overdue."""
        return self.status == TaskStatus.PENDING and time.time() > self.due_at


@dataclass
class EventHook(ScheduledTask):
    """Fires when specific data arrives."""

    event_type: str = ""  # e.g., "email_received", "price_drop"
    conditions: dict[str, Any] = field(default_factory=dict)
    trigger_count: int = 0
    max_triggers: int | None = None

    def __post_init__(self):
        self.task_type = "event_hook"

    def matches(self, event_data: dict[str, Any]) -> bool:
        """Check if event data matches conditions.

        Bare values mean equality (``{"kind": "email"}``); dict values
        select a predicate operator (``{"price": {"lt": 100}}``).  See
        :func:`evaluate_conditions`.
        """
        return evaluate_conditions(self.conditions, event_data)


def _match_condition(actual: Any, expected: Any) -> bool:
    """One predicate: bare value = equality, dict = operator."""
    if not isinstance(expected, dict):
        return actual == expected
    for op, want in expected.items():
        op = str(op).lower()
        try:
            if op == "eq":
                if not (actual == want):
                    return False
            elif op == "ne":
                if not (actual != want):
                    return False
            elif op == "gt":
                if not (actual is not None and actual > want):
                    return False
            elif op == "gte":
                if not (actual is not None and actual >= want):
                    return False
            elif op == "lt":
                if not (actual is not None and actual < want):
                    return False
            elif op == "lte":
                if not (actual is not None and actual <= want):
                    return False
            elif op == "contains":
                if want not in (actual or ""):
                    return False
            elif op == "icontains":
                if str(want).lower() not in str(actual or "").lower():
                    return False
            elif op == "in":
                if actual not in (want or []):
                    return False
            elif op == "nin":
                if actual in (want or []):
                    return False
            elif op == "startswith":
                if not str(actual or "").startswith(str(want)):
                    return False
            elif op == "endswith":
                if not str(actual or "").endswith(str(want)):
                    return False
            elif op == "regex":
                if not re.search(str(want), str(actual or "")):
                    return False
            else:
                _log.warning("unknown event-hook condition op %r — no match", op)
                return False
        except TypeError:
            # incomparable types (e.g. None > 5) simply don't match
            return False
    return True


def evaluate_conditions(conditions: dict[str, Any],
                        event_data: dict[str, Any]) -> bool:
    """True when every condition matches the event data.

    Keys support dotted paths (``{"user.tier": "pro"}``).  A missing key
    never matches an operator predicate (only ``ne``/``nin`` against a
    present-but-unequal value can pass — absent stays absent).

    Boolean combinators (MongoDB query-language style) compose groups::

        {"$or": [{"kind": "email"}, {"price": {"lt": 100}}]}
        {"$and": [{"kind": "email"}, {"$not": {"spam": True}}]}
        {"$not": {"user.tier": "free"}}
    """
    for key, expected in conditions.items():
        if key == "$or":
            if (not isinstance(expected, list) or not any(
                    isinstance(sub, dict)
                    and evaluate_conditions(sub, event_data)
                    for sub in expected)):
                return False
            continue
        if key == "$and":
            if (not isinstance(expected, list) or not all(
                    isinstance(sub, dict)
                    and evaluate_conditions(sub, event_data)
                    for sub in expected)):
                return False
            continue
        if key == "$not":
            if (not isinstance(expected, dict)
                    or evaluate_conditions(expected, event_data)):
                return False
            continue
        actual: Any = event_data
        for part in str(key).split("."):
            if isinstance(actual, dict) and part in actual:
                actual = actual[part]
            else:
                actual = None
                break
        if not _match_condition(actual, expected):
            return False
    return True


def _interpret_naive(dt: datetime, tz: str | None) -> datetime:
    """Attach ``tz`` to a naive datetime (aware datetimes pass through)."""
    if dt.tzinfo is not None:
        return dt
    if tz:
        from zoneinfo import ZoneInfo
        return dt.replace(tzinfo=ZoneInfo(tz))
    return dt


def _validate_tz(tz: str | None) -> str | None:
    """Validate an IANA timezone name (None/'' stays None).

    Raises :class:`~nomorals.scheduler.recurrence.CronTimezoneError`
    (a ValueError) so an unknown zone is refused by the same named
    type on every scheduling surface."""
    tz = (tz or "").strip()
    if not tz:
        return None
    try:
        from zoneinfo import ZoneInfo
        ZoneInfo(tz)
    except Exception:
        from .recurrence import CronTimezoneError

        raise CronTimezoneError(f"unknown timezone: {tz!r}")
    return tz


def _validate_policy(value: str, allowed: frozenset, name: str) -> str:
    """Validate a policy knob → normalized value.  Raises ValueError."""
    value = (value or "").strip().lower()
    if value not in allowed:
        raise ValueError(
            f"{name} must be one of {sorted(allowed)}, got {value!r}")
    return value


def _parse_quiet_hours(value: Any) -> tuple[str, str] | None:
    """Validate ``quiet_hours`` → (start, end) "HH:MM" strings.  Raises ValueError."""
    if value is None:
        return None
    if isinstance(value, str):
        parts = [p.strip() for p in value.split("-")]
        if len(parts) != 2:
            raise ValueError(
                f"quiet_hours must be 'HH:MM-HH:MM' or a (start, end) pair, "
                f"got {value!r}")
        start, end = parts
    else:
        try:
            start, end = value
        except (TypeError, ValueError):
            raise ValueError(
                f"quiet_hours must be 'HH:MM-HH:MM' or a (start, end) pair, "
                f"got {value!r}")
        start, end = str(start).strip(), str(end).strip()
    for label, hhmm in (("start", start), ("end", end)):
        if not re.fullmatch(r"\d{1,2}:\d{2}", hhmm):
            raise ValueError(
                f"quiet_hours {label} must be HH:MM, got {hhmm!r}")
        h, m = int(hhmm.split(":")[0]), int(hhmm.split(":")[1])
        if not (0 <= h <= 23 and 0 <= m <= 59):
            raise ValueError(
                f"quiet_hours {label} out of range: {hhmm!r}")
    return start, end


def _quiet_shift(now_ts: float, quiet: tuple[str, str] | None,
                 tz: str | None) -> float | None:
    """End-of-window timestamp when ``now_ts`` falls inside quiet hours.

    Returns None when not quiet right now.  Overnight windows
    (``23:00``–``07:00``) are handled.  Times are wall-clock in ``tz``
    (IANA) or server-local when None.
    """
    if not quiet:
        return None
    start_s, end_s = quiet
    sh, sm = int(start_s.split(":")[0]), int(start_s.split(":")[1])
    eh, em = int(end_s.split(":")[0]), int(end_s.split(":")[1])
    zone = None
    if tz:
        try:
            from zoneinfo import ZoneInfo
            zone = ZoneInfo(tz)
        except Exception as exc:
            record_failure("scheduler.quiet_shift_zone", exc)
            zone = None
    now_dt = datetime.fromtimestamp(now_ts, tz=zone)
    start_dt = now_dt.replace(hour=sh, minute=sm, second=0, microsecond=0)
    end_dt = now_dt.replace(hour=eh, minute=em, second=0, microsecond=0)
    if end_dt <= start_dt:
        # overnight window: which side of midnight is "now" on?
        if now_dt >= start_dt:
            end_dt += timedelta(days=1)    # today 23:00 → tomorrow 07:00
        else:
            start_dt -= timedelta(days=1)  # yesterday 23:00 → today 07:00
    if start_dt <= now_dt < end_dt:
        return end_dt.timestamp()
    return None


def _ts_date(ts: float, tz: str | None) -> Any:
    """Calendar date of a unix timestamp in ``tz`` (or server-local)."""
    zone = None
    if tz:
        try:
            from zoneinfo import ZoneInfo
            zone = ZoneInfo(tz)
        except Exception as exc:
            record_failure("scheduler.ts_date_zone", exc)
            zone = None
    return datetime.fromtimestamp(ts, tz=zone).date()


def _normalize_skip_dates(dates: Any) -> list[str]:
    """Skip-dates input → sorted ISO 'YYYY-MM-DD' strings.  Raises ValueError."""
    if not dates:
        return []
    if isinstance(dates, (str, datetime)):
        dates = [dates]
    out: set[str] = set()
    from datetime import date as _date
    for d in dates:
        if isinstance(d, datetime):
            out.add(d.date().isoformat())
        elif isinstance(d, _date):
            out.add(d.isoformat())
        elif isinstance(d, str):
            try:
                out.add(datetime.strptime(d.strip(), "%Y-%m-%d").date()
                        .isoformat())
            except ValueError:
                raise ValueError(
                    f"skip_dates entries must be YYYY-MM-DD, got {d!r}")
        else:
            raise ValueError(
                f"skip_dates entries must be dates or YYYY-MM-DD, got {d!r}")
    return sorted(out)


def _fmt_clock(dt: datetime) -> str:
    """'9:05 AM' — no platform-dependent strftime codes."""
    return f"{dt.hour % 12 or 12}:{dt.minute:02d} " \
        f"{'AM' if dt.hour < 12 else 'PM'}"


def _fmt_next(ts: float, tz: str | None = None) -> str:
    """Human firing label: 'today 9:00 AM', 'tomorrow 6:30 PM', …"""
    zone = None
    if tz:
        try:
            from zoneinfo import ZoneInfo
            zone = ZoneInfo(tz)
        except Exception as exc:
            record_failure("scheduler.fmt_next_zone", exc)
            zone = None
    dt = datetime.fromtimestamp(ts, tz=zone)
    today = datetime.now(tz=zone).date()
    if dt.date() == today:
        day = "today"
    elif dt.date() == today + timedelta(days=1):
        day = "tomorrow"
    elif dt.date() == today - timedelta(days=1):
        day = "yesterday"
    elif dt.date() < today + timedelta(days=7):
        day = dt.strftime("%A")  # "Monday"
    else:
        day = dt.strftime("%b %d")  # "Oct 21"
    return f"{day} {_fmt_clock(dt)}"


def _dtstart(now_ts: float, tz: str | None) -> datetime:
    """RRULE anchor datetime for ``now`` in ``tz`` (naive when no tz)."""
    if tz:
        from zoneinfo import ZoneInfo
        return datetime.fromtimestamp(now_ts, tz=ZoneInfo(tz))
    return datetime.fromtimestamp(now_ts)


def _next_rrule(rule_text: str, dtstart_ts: float, after_ts: float,
                tz: str | None) -> float | None:
    """Next RRULE occurrence strictly after ``after_ts`` (unix ts)."""
    rule = _rec_parse_rrule(rule_text, _dtstart(dtstart_ts, tz))
    return rule.next_timestamp(after_ts, tz or "")


class CronParser:
    """Parse cron expressions — now calendar-grade.

    Classic 5-field cron (minute hour day_of_month month day_of_week) plus
    the extended fields from :mod:`nomorals.scheduler.recurrence`:

    - ``L`` / ``LW`` / ``nW`` in day-of-month (last day, last weekday,
      nearest weekday)
    - ``n#k`` / ``nL`` in day-of-week (k-th / last *n* weekday)
    - ``?`` (no specific value), day names (``MON-FRI``), month names
      (``JAN-MAR``, full names too)

    Examples:
        "0 9 * * *"        - 9am every day
        "0 9 * * MON-FRI"  - 9am weekdays
        "0 9 * JAN *"      - 9am every day in January
        "0 9 * JAN-MAR *"  - 9am every day, January through March
        "*/15 * * * *"     - Every 15 minutes
        "0 0 1 * *"        - Midnight on 1st of each month
        "0 9 L * *"        - 9am on the last day of each month
        "0 9 * * 5#3"      - 9am on the 3rd Friday of each month
    """

    DAY_NAMES = {
        "SUN": 0, "MON": 1, "TUE": 2, "WED": 3,
        "THU": 4, "FRI": 5, "SAT": 6,
    }

    #: Month names → month number (abbreviations + full names, mirroring
    #: ``recurrence._MONTH_NAMES``; kept here so this parser stays
    #: usable without importing the recurrence module's privates).
    MONTH_NAMES = {
        "JAN": 1, "JANUARY": 1, "FEB": 2, "FEBRUARY": 2, "MAR": 3,
        "MARCH": 3, "APR": 4, "APRIL": 4, "MAY": 5, "JUN": 6, "JUNE": 6,
        "JUL": 7, "JULY": 7, "AUG": 8, "AUGUST": 8, "SEP": 9, "SEPT": 9,
        "SEPTEMBER": 9, "OCT": 10, "OCTOBER": 10, "NOV": 11,
        "NOVEMBER": 11, "DEC": 12, "DECEMBER": 12,
    }

    @classmethod
    def parse(cls, expr: str) -> dict[str, Any]:
        """Parse (and validate) a cron expression.

        Returns the classic component dict (``minute``/``hour``/
        ``day_of_month``/``month``/``day_of_week``); extended day fields
        that can't be expressed as sets come back as their original
        string, and ``spec`` always holds the parsed
        :class:`CronSpec`.  Raises ValueError on garbage.
        """
        spec = CronSpec(expr)  # validates eagerly
        out: dict[str, Any] = {"spec": spec}
        minute_s, hour_s, dom_s, month_s, dow_s = (
            p.strip() for p in spec.expression.split())
        out["minute"] = cls._parse_field(minute_s, 0, 59)
        out["hour"] = cls._parse_field(hour_s, 0, 23)
        out["month"] = cls._parse_field(
            cls._resolve_month_names(month_s), 1, 12)
        out["day_of_month"] = (cls._parse_field(dom_s, 1, 31)
                               if _is_plain_field(dom_s) else dom_s)
        out["day_of_week"] = (cls._parse_day_field(dow_s)
                              if _is_plain_field(dow_s) else dow_s)
        return out

    @classmethod
    def _parse_field(cls, field: str, min_val: int, max_val: int) -> set[int]:
        """Parse a classic cron field, including wrap ranges
        (``FRI-SUN``, ``NOV-FEB``), stepped ranges and lists."""
        out: set[int] = set()
        for part in str(field).split(","):
            part = part.strip()
            if not part:
                continue
            step = 1
            if "/" in part:
                part, step_s = part.split("/", 1)
                step = max(1, int(step_s))
            if part in ("*", "?"):
                seq = list(range(min_val, max_val + 1))
            elif "-" in part:
                a, b = part.split("-", 1)
                lo = int(cls._resolve_day_name(a.strip()))
                hi = int(cls._resolve_day_name(b.strip()))
                if lo <= hi:
                    seq = list(range(lo, hi + 1))
                else:  # wrap: FRI-SUN, NOV-FEB
                    seq = (list(range(lo, max_val + 1))
                           + list(range(min_val, hi + 1)))
            else:
                seq = [int(cls._resolve_day_name(part))]
            out.update(seq[::step])
        return out

    @classmethod
    def _resolve_day_name(cls, token: str) -> str:
        token = token.strip().upper()
        return str(cls.DAY_NAMES[token]) if token in cls.DAY_NAMES else token

    @classmethod
    def _resolve_month_names(cls, field: str) -> str:
        """Rewrite month names (JAN, JANUARY, …) to numbers.

        Longest names first: ``JANUARY`` must be rewritten before
        ``JAN`` (and ``SEPT`` before ``SEP``) or the abbreviation's
        word boundary never matches inside the longer name.
        """
        field = field.upper()
        for name in sorted(cls.MONTH_NAMES, key=len, reverse=True):
            field = re.sub(rf"\b{name}\b", str(cls.MONTH_NAMES[name]),
                           field)
        return field

    @classmethod
    def _parse_day_field(cls, field: str) -> set[int]:
        """Parse day of week field (supports names)."""
        if field == "*":
            return set(range(7))

        # Replace day names with numbers
        for name, num in cls.DAY_NAMES.items():
            field = field.replace(name, str(num))

        return cls._parse_field(field, 0, 6)

    @classmethod
    def next_run(cls, expr: str, after: float | None = None,
                 tz: str | None = None) -> float:
        """Next run time for a cron expression, strictly after ``after``.

        ``tz`` is an optional IANA timezone name — the wall-clock math
        runs in that zone (DST-safe).  Without it, server-local time.
        """
        after = after if after is not None else time.time()
        return _rec_next_cron(
            expr, datetime.fromtimestamp(after), tz or "")


def _is_plain_field(field: str) -> bool:
    """True when a cron field uses only classic syntax (set-expressible)."""
    return not re.search(r"[LW#?]", field.upper())


class Scheduler:
    """Production-grade scheduler with cron, reminders, and event hooks.

    .. deprecated:: scheduler-unification (games-classes slice 2)
       Retired: use the canonical agent scheduler
       (:mod:`nomorals.agents.scheduler`) via
       :class:`nomorals.scheduler.facade.SchedulerFacade`. See the
       module docstring.

    Resource-aware: pass a ``resources`` advisor (e.g. an injected
    ``nomorals.os.resources.ResourceManager``) and each tick consults it
    once.  While the advisory reports pressure (throttled or not ok),
    heavy tasks are deferred to the next tick — never dropped — while
    light tasks (reminders, notifications) still run.  A task is heavy
    when its metadata sets ``heavy: true`` or a numeric ``weight`` at or
    above :data:`HEAVY_WEIGHT_THRESHOLD`; the default is light.
    """

    def __init__(
        self,
        db: Database,
        resources: ResourceAdvisor | None = None,
        run_history_limit: int | None = 100,
        *,
        missed_grace_s: float | None = None,
        claim_stale_after_s: float | None = None,
        result_limit: int | None = None,
        due_batch_size: int | None = None,
        max_concurrent: int | None = None,
        settings: Any = None,
        tune: Any = None,
    ) -> None:
        warnings.warn(
            "nomorals.scheduler.scheduler.Scheduler is deprecated: the "
            "canonical scheduler is nomorals.agents.scheduler.Scheduler "
            "(schedule_jobs), reached via SchedulerFacade; migrate live "
            "rows with nomorals.scheduler.migration.migrate_legacy_jobs "
            "(`nm schedule migrate`)",
            DeprecationWarning, stacklevel=2)
        self.db = db
        # Injected advisor (L6 wiring happens at the entry point, never here).
        # None = ungated scheduling, fully backwards compatible.
        self._resources = resources
        # task_id -> number of times deferred under resource pressure
        self._deferrals: dict[str, int] = {}
        self._action_handlers: dict[str, Callable] = {}
        self._running = False
        self._worker_thread: threading.Thread | None = None
        #: task_ids with an execution in flight right now (overlap policies).
        self._in_flight: set[str] = set()
        self._flight_lock = threading.Lock()
        #: event -> list of listener callbacks (sync or async).
        self._listeners: dict[str, list[Callable]] = {}
        self._listeners_lock = threading.Lock()
        #: per-task execution-history retention; 0 = unlimited.
        self.run_history_limit = (100 if run_history_limit is None
                                  else max(0, int(run_history_limit)))
        #: skip-policy lateness within this grace still fires.
        self.missed_grace_s = max(0.0, float(
            missed_grace_s if missed_grace_s is not None
            else _env_float("NM_SCHEDULER_MISSED_GRACE_S", 300.0)))
        #: a running claim older than this is stale (0 = any age at
        #: startup recovery, since a fresh process owns no flights).
        self.claim_stale_after_s = max(0.0, float(
            claim_stale_after_s if claim_stale_after_s is not None
            else _env_float("NM_SCHEDULER_CLAIM_STALE_S", 300.0)))
        #: stored result truncation; 0 = unlimited.
        self.result_limit = max(0, int(
            result_limit if result_limit is not None
            else _env_float("NM_SCHEDULER_RESULT_LIMIT", 2000)))
        self._overlap_recorded: set[tuple[str, float]] = set()
        #: Due rows materialized per batch in tick/catch-up.  Every
        #: due task still fires in the same tick — pagination bounds
        #: memory, not work (probe 2026-12-12: one tick loaded 3,000
        #: FUTURE one-time tasks, 2.9MB and 0.24s of the 1s loop).
        #: 0 = one unbounded query per kind (explicit opt-out).
        if due_batch_size is not None:
            self.due_batch_size = max(0, int(due_batch_size))
        elif os.environ.get("NM_SCHEDULER_DUE_BATCH") not in (None, ""):
            self.due_batch_size = max(0, int(_env_float(
                "NM_SCHEDULER_DUE_BATCH", 128)))
        else:
            self.due_batch_size = 128
        #: Firing width (wave 3): due jobs fire in parallel on
        #: priority lanes instead of inline-serially in the tick.
        #: Explicit kwarg > env > runtune envelope/tune > profile.
        self.max_concurrent = (
            max(1, int(max_concurrent)) if max_concurrent is not None
            else _legacy_scheduler_width(settings, tune))
        self._lanes: Any = None
        self._lanes_lock = threading.Lock()
        #: task_id -> future for firings dispatched but not settled.
        #: The tick skips these rows instead of re-dispatching them
        #: (a duplicate would trip overlap-skip and consume the next
        #: firing), which is what lets the worker loop keep ticking
        #: while one job hangs: the hung job wedges only its lane.
        self._dispatched: dict[str, Any] = {}
        self._dispatched_lock = threading.Lock()
        self._instance_id = new_id("sched")
        #: claim token -> stop event for lease-renewal heartbeats.
        self._lease_stops: dict[str, threading.Event] = {}
        self._lease_lock = threading.Lock()
        self._generation = 0
        self._stopping = False
        self._last_tick_at: float | None = None
        #: Tick-stall watchdog (hang-fix 2026-12-13): the tick runs
        #: jobs sequentially on one thread and a sync handler runs
        #: with no timeout, so one hung job wedges the whole tick
        #: while ``_last_tick_at`` (set at tick start) still looks
        #: fresh. ``_tick_started_at`` + ``_tick_job`` name the
        #: in-flight tick; the watchdog thread stack-dumps + journals
        #: it past the threshold. Detection only — the scheduler's
        #: stated no-cap doctrine means no job is killed for running
        #: long; the wedge becomes visible instead of silent.
        #: Env NM_USER_SCHEDULER_TICK_STALL_S, default 300 s, 0 = off.
        self._tick_started_at: float | None = None
        self._tick_job: str | None = None
        self._tick_stall_reported_at: float | None = None
        self._tick_stall_s = _env_float(
            "NM_USER_SCHEDULER_TICK_STALL_S", 300.0)
        self._tick_watchdog_thread: threading.Thread | None = None
        self._tick_watchdog_stop = threading.Event()
        self._started_at: float | None = None
        self._tick_errors = 0
        #: Consecutive tick-query failures (H-25) + mission watchdog
        #: (an injected MissionRunner; None = no watchdog on this tick).
        self._tick_query_failures = 0
        self.mission_runner = None
        self._ensure_schema()
        _log.info("Scheduler initialized")

    def _ensure_schema(self) -> None:
        """Create scheduler tables."""
        with self.db.transaction():
            self.db.execute("""
                CREATE TABLE IF NOT EXISTS scheduled_tasks (
                    task_id TEXT PRIMARY KEY,
                    task_type TEXT NOT NULL,
                    action TEXT NOT NULL,
                    parameters TEXT NOT NULL DEFAULT '{}',
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    metadata TEXT NOT NULL DEFAULT '{}'
                )
            """)

            self.db.execute("""
                CREATE TABLE IF NOT EXISTS cron_jobs (
                    task_id TEXT PRIMARY KEY,
                    cron_expr TEXT NOT NULL,
                    next_run REAL NOT NULL,
                    last_run REAL,
                    run_count INTEGER NOT NULL DEFAULT 0,
                    max_runs INTEGER,
                    goal_id TEXT,
                    FOREIGN KEY (task_id) REFERENCES scheduled_tasks(task_id)
                )
            """)

            self.db.execute("""
                CREATE TABLE IF NOT EXISTS reminders (
                    task_id TEXT PRIMARY KEY,
                    text TEXT NOT NULL,
                    due_at REAL NOT NULL,
                    user_id TEXT NOT NULL,
                    snooze_count INTEGER NOT NULL DEFAULT 0,
                    completed_at REAL,
                    FOREIGN KEY (task_id) REFERENCES scheduled_tasks(task_id)
                )
            """)

            self.db.execute("""
                CREATE TABLE IF NOT EXISTS event_hooks (
                    task_id TEXT PRIMARY KEY,
                    event_type TEXT NOT NULL,
                    conditions TEXT NOT NULL DEFAULT '{}',
                    trigger_count INTEGER NOT NULL DEFAULT 0,
                    max_triggers INTEGER,
                    FOREIGN KEY (task_id) REFERENCES scheduled_tasks(task_id)
                )
            """)

            self.db.execute("""
                CREATE INDEX IF NOT EXISTS idx_tasks_status
                ON scheduled_tasks(status)
            """)

            self.db.execute("""
                CREATE INDEX IF NOT EXISTS idx_cron_next_run
                ON cron_jobs(next_run)
            """)

            self.db.execute("""
                CREATE INDEX IF NOT EXISTS idx_reminders_due
                ON reminders(due_at)
            """)

            # Per-execution history: one row per firing, pruned to
            # run_history_limit per task (observability + "what ran when").
            # ``status`` (AA-67) is the run's true state — ran / failed /
            # skipped / missed / suppressed; ``ok`` alone cannot say
            # "never ran", and skipped/missed firings were journaled
            # ok=True before this column existed.
            self.db.execute("""
                CREATE TABLE IF NOT EXISTS task_runs (
                    id TEXT PRIMARY KEY,
                    task_id TEXT NOT NULL,
                    started_at REAL NOT NULL,
                    finished_at REAL NOT NULL,
                    seconds REAL NOT NULL DEFAULT 0,
                    ok INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT '',
                    result TEXT NOT NULL DEFAULT '',
                    trigger_source TEXT NOT NULL DEFAULT ''
                )
            """)
            try:
                self.db.execute(
                    "ALTER TABLE task_runs ADD COLUMN status "
                    "TEXT NOT NULL DEFAULT ''")
            except Exception as exc:  # noqa: BLE001 — pre-existing DBs
                if "duplicate column" not in str(exc).lower():
                    _log.debug("task_runs status column ensure failed: "
                               "%s", exc)

            self.db.execute("""
                CREATE INDEX IF NOT EXISTS idx_task_runs_task
                ON task_runs(task_id, started_at DESC)
            """)
            for _col, _decl in (
                    ("fail_count", "INTEGER NOT NULL DEFAULT 0"),
                    ("claim_token", "TEXT NOT NULL DEFAULT ''"),
                    ("claimed_at", "REAL"),
                    ("last_error", "TEXT NOT NULL DEFAULT ''"),
                    ("paused_at", "REAL")):
                try:
                    self.db.execute(
                        f"ALTER TABLE scheduled_tasks ADD COLUMN "
                        f"{_col} {_decl}")
                except Exception as exc:  # noqa: BLE001
                    if "duplicate column" not in str(exc).lower():
                        _log.debug("scheduled_tasks %s ensure failed: %s",
                                   _col, exc)
            self.db.execute("""
                CREATE INDEX IF NOT EXISTS idx_tasks_status_type
                ON scheduled_tasks(status, task_type)
            """)

    # ── Cron Jobs ────────────────────────────────────────────────────────────

    async def schedule_cron(
        self,
        task_id: str | None,
        cron_expr: str,
        action: str,
        parameters: dict[str, Any] | None = None,
        *,
        max_runs: int | None = None,
        goal_id: str | None = None,
        heavy: bool = False,
        weight: float = 0.0,
        tz: str | None = None,
        missed_fire_policy: str = "fire_now",
        stale_after_s: float = 24 * 3600,
        overlap_policy: str = "skip",
        timeout_s: float = 0.0,
        max_attempts: int = 1,
        retry_base_s: float = 60.0,
        jitter_s: float = 0.0,
        pause_on_failure: bool = False,
        skip_dates: Any = None,
        missed_grace_s: float | None = None,
        resume_shift: bool = True,
    ) -> CronJob:
        """Schedule a recurring cron job.

        Args:
            task_id: Unique task ID (generated if None)
            cron_expr: Cron expression (e.g., "0 9 * * MON-FRI"; extended:
                "0 9 L * *", "0 9 * * 5#3") — or natural language like
                "every weekday at 9am" (anything :func:`parse_natural_schedule`
                maps to cron; rrule-shaped phrases raise and point at
                :meth:`schedule_rrule`)
            action: Action to execute
            parameters: Action parameters
            max_runs: Maximum executions (None = unlimited)
            goal_id: Optional goal that owns this job
            heavy: Mark as heavy work (deferred while resources are pressured)
            weight: Numeric weight; >= HEAVY_WEIGHT_THRESHOLD counts as heavy
            tz: IANA timezone for the schedule (DST-safe); None = server local
            missed_fire_policy: "fire_now" (coalesce one run) or "skip"
            stale_after_s: a firing older than this is stale (skipped)
            overlap_policy: "concurrent" | "skip" | "queue" when a previous
                run is still in flight
            timeout_s: per-execution wall-clock cap (0 = no cap)
            max_attempts: tries before dead-lettering (>= 1)
            retry_base_s: base delay for exponential retry backoff
            jitter_s: uniform random delay in [0, jitter_s] added to every
                firing (systemd ``RandomizedDelaySec`` / Temporal ``--jitter``
                — spreads the thundering herd when many jobs share a slot)
            pause_on_failure: pause the schedule on first failure (Temporal
                ``--pause-on-failure``) instead of retry-spamming; resume with
                :meth:`resume`
            skip_dates: dates the job never fires on ("2026-12-25",
                ``datetime``/``date`` objects, or lists thereof — holidays,
                maintenance windows)

        Returns:
            CronJob object

        Raises:
            ValueError: bad expression/timezone/policy, or ``task_id``
                already exists (idempotent callers: reuse the id).
        """
        task_id = task_id or new_id("cron")
        self._raise_if_exists(task_id)
        parameters = parameters or {}
        tz = _validate_tz(tz)
        missed_fire_policy = _validate_policy(
            missed_fire_policy, MISSED_FIRE_POLICIES, "missed_fire_policy")
        overlap_policy = _validate_policy(
            overlap_policy, OVERLAP_POLICIES, "overlap_policy")
        skips = _normalize_skip_dates(skip_dates)
        cron_expr = self._resolve_cron_expr(cron_expr)
        # Refuse unschedulable expressions BY NAME at schedule time:
        # a well-formed expression that can never fire (e.g. Feb 31)
        # raises CronNeverMatchesError here instead of being stored
        # dead.  (Parse garbage already raised in _resolve_cron_expr.)
        _validate_cron(cron_expr, tz or "")
        metadata = {
            "heavy": heavy, "weight": weight, "tz": tz or "",
            "missed_fire_policy": missed_fire_policy,
            "stale_after_s": max(60.0, float(stale_after_s or 3600)),
            "overlap_policy": overlap_policy,
            "timeout_s": max(0.0, float(timeout_s or 0.0)),
            "max_attempts": max(1, int(max_attempts or 1)),
            "retry_base_s": max(5.0, float(retry_base_s or 60.0)),
            "jitter_s": max(0.0, float(jitter_s or 0.0)),
            "pause_on_failure": bool(pause_on_failure),
            "missed_grace_s": (None if missed_grace_s is None
                               else max(0.0, float(missed_grace_s))),
            "resume_shift": bool(resume_shift),
            "skip_dates": skips,
            "fail_count": 0,
            "recurrence": "cron",
        }

        # Validate cron expression (raises on garbage); tz-aware.
        next_run = self._next_valid(
            {"cron_expr": cron_expr, "task_id": task_id,
             "created_at": time.time()},
            metadata, time.time())

        # Create task
        with self.db.transaction():
            self.db.execute("""
                INSERT INTO scheduled_tasks (task_id, task_type, action, parameters, status, created_at, updated_at, metadata)
                VALUES (?, 'cron', ?, ?, 'pending', ?, ?, ?)
            """, (task_id, action, json.dumps(parameters), time.time(), time.time(),
                  json.dumps(metadata)))

            self.db.execute("""
                INSERT INTO cron_jobs (task_id, cron_expr, next_run, last_run, run_count, max_runs, goal_id)
                VALUES (?, ?, ?, NULL, 0, ?, ?)
            """, (task_id, cron_expr, next_run, max_runs, goal_id))

        job = CronJob(
            task_id=task_id,
            action=action,
            parameters=parameters,
            metadata=metadata,
            cron_expr=cron_expr,
            next_run=next_run,
            max_runs=max_runs,
            goal_id=goal_id,
        )

        _log.info(f"Scheduled cron job: {task_id} ({cron_expr})")
        return job

    async def schedule_rrule(
        self,
        task_id: str | None,
        rrule: str,
        action: str,
        parameters: dict[str, Any] | None = None,
        *,
        max_runs: int | None = None,
        goal_id: str | None = None,
        heavy: bool = False,
        weight: float = 0.0,
        tz: str | None = None,
        missed_fire_policy: str = "fire_now",
        stale_after_s: float = 24 * 3600,
        overlap_policy: str = "skip",
        timeout_s: float = 0.0,
        max_attempts: int = 1,
        retry_base_s: float = 60.0,
        jitter_s: float = 0.0,
        pause_on_failure: bool = False,
        skip_dates: Any = None,
        missed_grace_s: float | None = None,
        resume_shift: bool = True,
    ) -> CronJob:
        """Schedule a recurring task from an RFC 5545 RRULE.

        Calendar-grade recurrence cron can't express, e.g.
        ``FREQ=MONTHLY;BYDAY=2TU`` (2nd Tuesday) or
        ``FREQ=MONTHLY;BYDAY=FR;BYSETPOS=-1`` (last Friday).  Stored in
        the cron_jobs table (RRULE text in ``cron_expr``, marker in
        metadata).  Same policy knobs as :meth:`schedule_cron`, plus
        natural-language schedules (``"every 2nd tuesday"``) via
        :func:`parse_natural_schedule`.
        """
        task_id = task_id or new_id("rrule")
        self._raise_if_exists(task_id)
        parameters = parameters or {}
        tz = _validate_tz(tz)
        missed_fire_policy = _validate_policy(
            missed_fire_policy, MISSED_FIRE_POLICIES, "missed_fire_policy")
        overlap_policy = _validate_policy(
            overlap_policy, OVERLAP_POLICIES, "overlap_policy")
        rule_text = (rrule or "").strip()
        if rule_text.upper().startswith("RRULE:"):
            rule_text = rule_text[6:].strip()
        if not rule_text or "FREQ=" not in rule_text.upper():
            # maybe natural language ("every 2nd tuesday", "last friday …")
            try:
                kind, expr = _parse_natural_schedule(rule_text)
            except ValueError:
                kind, expr = None, rule_text
            if kind == "rrule":
                rule_text = expr
            elif kind == "cron":
                raise ValueError(
                    f"{rrule!r} is a plain cron schedule — "
                    "use schedule_cron()")
        now_ts = time.time()
        dtstart = _dtstart(now_ts, tz)
        _rec_parse_rrule(rule_text, dtstart)  # raises on garbage
        skips = _normalize_skip_dates(skip_dates)
        metadata = {
            "heavy": heavy, "weight": weight, "tz": tz or "",
            "missed_fire_policy": missed_fire_policy,
            "stale_after_s": max(60.0, float(stale_after_s or 3600)),
            "overlap_policy": overlap_policy,
            "timeout_s": max(0.0, float(timeout_s or 0.0)),
            "max_attempts": max(1, int(max_attempts or 1)),
            "retry_base_s": max(5.0, float(retry_base_s or 60.0)),
            "jitter_s": max(0.0, float(jitter_s or 0.0)),
            "pause_on_failure": bool(pause_on_failure),
            "missed_grace_s": (None if missed_grace_s is None
                               else max(0.0, float(missed_grace_s))),
            "resume_shift": bool(resume_shift),
            "skip_dates": skips,
            "fail_count": 0,
            "recurrence": "rrule",
        }
        nxt = self._next_valid(
            {"cron_expr": rule_text, "task_id": task_id,
             "created_at": now_ts},
            metadata, now_ts)
        if nxt is None:
            raise ValueError(
                f"RRULE yields no future occurrences: {rrule!r}")
        with self.db.transaction():
            self.db.execute("""
                INSERT INTO scheduled_tasks (task_id, task_type, action, parameters, status, created_at, updated_at, metadata)
                VALUES (?, 'cron', ?, ?, 'pending', ?, ?, ?)
            """, (task_id, action, json.dumps(parameters), now_ts, now_ts,
                  json.dumps(metadata)))
            self.db.execute("""
                INSERT INTO cron_jobs (task_id, cron_expr, next_run, last_run, run_count, max_runs, goal_id)
                VALUES (?, ?, ?, NULL, 0, ?, ?)
            """, (task_id, rule_text, nxt, max_runs, goal_id))
        job = CronJob(
            task_id=task_id, action=action, parameters=parameters,
            metadata=metadata, cron_expr=rule_text, next_run=nxt,
            max_runs=max_runs, goal_id=goal_id)
        _log.info(f"Scheduled rrule task: {task_id} ({rule_text})")
        return job

    async def cancel_cron(self, task_id: str) -> bool:
        """Cancel a cron job.  False for unknown / non-cron / terminal."""
        with self.db.transaction():
            cur = self.db.execute(
                "UPDATE scheduled_tasks SET status = 'cancelled', "
                "updated_at = ? WHERE task_id = ? AND task_type = 'cron' "
                "AND status NOT IN ('completed','cancelled','dead',"
                "'missed')",
                (time.time(), task_id))
            ok = bool(getattr(cur, "rowcount", 0))
        if ok:
            _log.info(f"Cancelled cron job: {task_id}")
        return ok

    async def cancel_task(self, task_id: str) -> bool:
        """Cancel any non-terminal task.  False when unknown/terminal."""
        with self.db.transaction():
            cur = self.db.execute(
                "UPDATE scheduled_tasks SET status = 'cancelled', "
                "updated_at = ? WHERE task_id = ? AND status NOT IN "
                "('completed','cancelled','dead','missed')",
                (time.time(), task_id))
            return bool(getattr(cur, "rowcount", 0))

    async def pause(self, task_id: str) -> bool:
        """Suspend a task without deleting it (K8s ``suspend``).

        Scheduling stops; in-flight runs are unaffected.  Works for
        cron, reminder, and one-time tasks.
        """
        ok = await self._set_status(task_id, TaskStatus.PAUSED,
                                    ("pending", "snoozed", "parked"))
        if ok:
            now = time.time()
            try:
                with self.db.transaction():
                    self.db.execute(
                        "UPDATE scheduled_tasks SET paused_at = ? "
                        "WHERE task_id = ?", (now, task_id))
            except Exception as exc:  # noqa: BLE001
                record_failure("scheduler.pause_stamp", exc)
            self._write_meta(task_id, {"paused_at": now})
        return ok

    async def resume(self, task_id: str, *,
                     shift_due: bool | None = None) -> bool:
        """Resume a paused task.

        Cron recomputes next_run from now.  Reminders / one-time
        tasks shift their due time by the paused duration (so a
        reminder paused over a weekend is not instantly overdue),
        unless ``shift_due=False`` or the task was created with
        ``resume_shift=False``.
        """
        row = self.db.query_one(
            "SELECT * FROM scheduled_tasks WHERE task_id = ?", (task_id,))
        if not row or row["status"] != TaskStatus.PAUSED.value:
            return False
        row = dict(row)
        meta = self._row_metadata(row)
        now = time.time()
        paused_at = float(row.get("paused_at") or meta.get("paused_at")
                          or 0.0)
        paused_for = max(0.0, now - paused_at) if paused_at else 0.0
        shift = (bool(meta.get("resume_shift", True))
                 if shift_due is None else bool(shift_due))
        if row["task_type"] == "cron":
            cron = self.db.query_one(
                "SELECT * FROM cron_jobs WHERE task_id = ?", (task_id,))
            if cron:
                nxt = self._next_recurrence(dict(cron), meta, now)
                if nxt is not None:
                    with self.db.transaction():
                        self.db.execute(
                            "UPDATE cron_jobs SET next_run = ? WHERE task_id = ?",
                            (nxt, task_id))
        elif shift and paused_for > 0 and row["task_type"] == "reminder":
            with self.db.transaction():
                self.db.execute(
                    "UPDATE reminders SET due_at = due_at + ? "
                    "WHERE task_id = ?", (paused_for, task_id))
        elif shift and paused_for > 0 and row["task_type"] == "one_time":
            run_at = float(meta.get("run_at") or 0.0)
            if run_at:
                self._write_meta(task_id, {"run_at": run_at + paused_for})
        ok = await self._set_status(task_id, TaskStatus.PENDING, ("paused",))
        if ok:
            self._write_meta(task_id, {"paused_at": None})
            try:
                with self.db.transaction():
                    self.db.execute(
                        "UPDATE scheduled_tasks SET paused_at = NULL "
                        "WHERE task_id = ?", (task_id,))
            except Exception as exc:  # noqa: BLE001
                record_failure("scheduler.resume_stamp", exc)
        return ok

    async def revive_task(self, task_id: str, *,
                          when: float | None = None) -> bool:
        """Revive a dead / parked / quarantined / missed / failed task.

        Resets the failure count (row column + metadata), clears the
        recorded error, and re-arms the schedule: cron recomputes
        next_run, reminders/one-time tasks become due at ``when``
        (default: now).  False for unknown or non-revivable tasks.
        """
        row = self.db.query_one(
            "SELECT * FROM scheduled_tasks WHERE task_id = ?", (task_id,))
        if not row:
            return False
        row = dict(row)
        if row.get("status") not in ("dead", "parked", "quarantined",
                                     "missed", "failed", "paused"):
            return False
        meta = self._row_metadata(row)
        now = time.time()
        due = float(when) if when is not None else now
        with self.db.transaction():
            cur = self.db.execute(
                "UPDATE scheduled_tasks SET status = 'pending', "
                "fail_count = 0, claim_token = '', claimed_at = NULL, "
                "last_error = '', paused_at = NULL, updated_at = ? "
                "WHERE task_id = ? AND status = ?",
                (now, task_id, row["status"]))
            if not getattr(cur, "rowcount", 0):
                return False
            if row["task_type"] == "reminder":
                self.db.execute(
                    "UPDATE reminders SET due_at = ?, "
                    "completed_at = NULL WHERE task_id = ?",
                    (due, task_id))
        if row["task_type"] == "cron":
            cron = self.db.query_one(
                "SELECT * FROM cron_jobs WHERE task_id = ?", (task_id,))
            if cron:
                nxt = (due if when is not None else
                       self._next_recurrence(dict(cron), meta, now))
                if nxt is not None:
                    with self.db.transaction():
                        self.db.execute(
                            "UPDATE cron_jobs SET next_run = ? "
                            "WHERE task_id = ?", (nxt, task_id))
        if row["task_type"] == "one_time":
            self._write_meta(task_id, {"run_at": due})
        self._write_meta(task_id, {"fail_count": 0, "parked_reason": None,
                                   "quarantine_error": None,
                                   "paused_at": None})
        self._emit("revived", {"task_id": task_id,
                               "action": row.get("action")})
        _log.info("revived task %s (was %s)", task_id, row["status"])
        return True

    #: Alias: dead-letter requeue.
    async def requeue_task(self, task_id: str, *,
                           when: float | None = None) -> bool:
        return await self.revive_task(task_id, when=when)

    async def _set_status(self, task_id: str, status: TaskStatus,
                          from_statuses: tuple[str, ...]) -> bool:
        """Transition a task's status from one of ``from_statuses``."""
        allowed = ", ".join("?" for _ in from_statuses)
        with self.db.transaction():
            cur = self.db.execute(
                "UPDATE scheduled_tasks SET status = ?, updated_at = ? "
                f"WHERE task_id = ? AND status IN ({allowed})",
                (status.value, time.time(), task_id, *from_statuses))
            return bool(cur.rowcount)

    async def get_cron(self, task_id: str) -> CronJob | None:
        """Fetch one cron/rrule job by id."""
        row = self.db.query_one(
            """SELECT t.*, c.cron_expr, c.next_run, c.last_run, c.run_count,
                      c.max_runs, c.goal_id
               FROM scheduled_tasks t JOIN cron_jobs c ON t.task_id = c.task_id
               WHERE t.task_id = ?""", (task_id,))
        if not row:
            return None
        return CronJob(
            task_id=row["task_id"], action=row["action"],
            parameters=_safe_params(row),
            status=TaskStatus(row["status"]),
            metadata=self._row_metadata(row),
            cron_expr=row["cron_expr"], next_run=row["next_run"],
            last_run=row["last_run"], run_count=row["run_count"],
            max_runs=row["max_runs"], goal_id=row["goal_id"])

    async def reschedule_cron(self, task_id: str, cron_expr: str | None = None,
                              rrule: str | None = None) -> CronJob | None:
        """Change a cron job's recurrence; recomputes next_run from now.

        Pass ``cron_expr`` or ``rrule`` (not both).  Returns the updated
        job, or None when the task doesn't exist / isn't a cron task.
        """
        if (cron_expr is None) == (rrule is None):
            raise ValueError("pass exactly one of cron_expr / rrule")
        row = await self.get_cron(task_id)
        if not row:
            return None
        meta = dict(row.metadata)
        tz = meta.get("tz") or None
        now_ts = time.time()
        if cron_expr is not None:
            new_expr = self._resolve_cron_expr(cron_expr)
            _validate_cron(new_expr, tz or "")  # refuse never-matching by name
            recurrence = "cron"
            nxt = self._next_valid(
                {"cron_expr": new_expr, "task_id": task_id,
                 "created_at": now_ts},
                {**meta, "recurrence": "cron"}, now_ts)
        else:
            rule_text = (rrule or "").strip()
            if rule_text.upper().startswith("RRULE:"):
                rule_text = rule_text[6:].strip()
            _rec_parse_rrule(rule_text, _dtstart(now_ts, tz))
            new_expr, recurrence = rule_text, "rrule"
            nxt = self._next_valid(
                {"cron_expr": rule_text, "task_id": task_id,
                 "created_at": now_ts},
                {**meta, "recurrence": "rrule"}, now_ts)
            if nxt is None:
                raise ValueError(
                    f"RRULE yields no future occurrences: {rrule!r}")
        meta["recurrence"] = recurrence
        with self.db.transaction():
            self.db.execute(
                "UPDATE cron_jobs SET cron_expr = ?, next_run = ? WHERE task_id = ?",
                (new_expr, nxt, task_id))
            self.db.execute(
                "UPDATE scheduled_tasks SET metadata = ?, updated_at = ? "
                "WHERE task_id = ?",
                (json.dumps(meta), now_ts, task_id))
        return await self.get_cron(task_id)

    def _next_recurrence(self, cron_row: dict[str, Any],
                         meta: dict[str, Any], after_ts: float) -> float | None:
        """Next firing for a cron/rrule row strictly after ``after_ts``."""
        tz = meta.get("tz") or None
        expr = cron_row["cron_expr"]
        if meta.get("recurrence") == "rrule":
            created = float(cron_row.get("created_at") or after_ts)
            task = self.db.query_one(
                "SELECT created_at FROM scheduled_tasks WHERE task_id = ?",
                (cron_row["task_id"],))
            if task and task["created_at"]:
                created = float(task["created_at"])
            return _next_rrule(expr, created, after_ts, tz)
        return CronParser.next_run(expr, after_ts, tz=tz)

    def _raise_if_exists(self, task_id: str) -> None:
        """Idempotent-add guard: a clear error beats sqlite IntegrityError."""
        row = self.db.query_one(
            "SELECT task_id FROM scheduled_tasks WHERE task_id = ?",
            (task_id,))
        if row:
            raise ValueError(f"task_id {task_id!r} already exists")

    @staticmethod
    def _resolve_cron_expr(cron_expr: str) -> str:
        """Accept a cron expression or natural language ('every weekday at
        9am').  Natural-language phrases that map to RRULE raise a
        ValueError pointing at :meth:`schedule_rrule`."""
        text = (cron_expr or "").strip()
        if not text:
            raise ValueError("empty cron expression")
        try:
            CronParser.parse(text)  # validates eagerly
            return text
        except ValueError:
            pass
        kind, expr = _parse_natural_schedule(text)  # raises when unknown
        if kind != "cron":
            raise ValueError(
                f"{text!r} needs an RRULE schedule — use schedule_rrule()")
        return expr

    @staticmethod
    def _apply_jitter(ts: float, meta: dict[str, Any]) -> float:
        """Uniform [0, jitter_s] delay per firing (Temporal --jitter /
        systemd RandomizedDelaySec gold).  0 (default) = exact."""
        jitter = max(0.0, float(meta.get("jitter_s") or 0.0))
        return ts + random.uniform(0, jitter) if jitter > 0 else ts

    def _next_valid(self, cron_row: dict[str, Any], meta: dict[str, Any],
                    after_ts: float, *, apply_jitter: bool = True,
                    ) -> float | None:
        """Next firing strictly after ``after_ts`` with skip-dates + jitter.

        Firings landing on a ``skip_dates`` calendar day (in the job's tz)
        are skipped forward (cap: 400 skips, then the series is treated as
        exhausted).  Jitter is applied last; ``preview()`` passes
        ``apply_jitter=False`` for nominal times.
        """
        tz = meta.get("tz") or None
        skips = set(meta.get("skip_dates") or [])
        nxt = self._next_recurrence(cron_row, meta, after_ts)
        guard = 0
        while nxt is not None and skips and guard < 400:
            if _ts_date(nxt, tz).isoformat() not in skips:
                break
            nxt = self._next_recurrence(cron_row, meta, nxt)
            guard += 1
        if nxt is None:
            return None
        return self._apply_jitter(nxt, meta) if apply_jitter else nxt

    async def list_cron_jobs(self, *, active_only: bool = True) -> list[CronJob]:
        """List all cron jobs."""
        query = """
            SELECT t.*, c.* FROM scheduled_tasks t
            JOIN cron_jobs c ON t.task_id = c.task_id
        """
        if active_only:
            query += " WHERE t.status IN ('pending', 'paused')"

        rows = self.db.query(query)

        jobs = []
        for row in rows:
            jobs.append(CronJob(
                task_id=row["task_id"],
                action=row["action"],
                parameters=_safe_params(row),
                status=TaskStatus(row["status"]),
                metadata=self._row_metadata(row),
                cron_expr=row["cron_expr"],
                next_run=row["next_run"],
                last_run=row["last_run"],
                run_count=row["run_count"],
                max_runs=row["max_runs"],
                goal_id=row["goal_id"],
            ))

        return jobs

    # ── Reminders ────────────────────────────────────────────────────────────

    async def create_reminder(
        self,
        text: str,
        due_at: datetime | float | str,
        user_id: str,
        *,
        action: str = "send_reminder",
        parameters: dict[str, Any] | None = None,
        heavy: bool = False,
        weight: float = 0.0,
        tz: str | None = None,
        missed_fire_policy: str = "fire_now",
        stale_after_s: float = 6 * 3600,
        overlap_policy: str = "skip",
        timeout_s: float = 0.0,
        max_attempts: int = 1,
        retry_base_s: float = 60.0,
        nag_every_s: float = 0.0,
        max_nags: int = 0,
        quiet_hours: Any = None,
        missed_grace_s: float | None = None,
        resume_shift: bool = True,
        pause_on_failure: bool = False,
    ) -> Reminder:
        """Create a reminder.

        Args:
            text: Reminder text
            due_at: When reminder is due — a datetime, unix timestamp, or
                natural language ("in 20 minutes", "tomorrow at 8am",
                "next monday at 9").  Naive datetimes are interpreted in
                ``tz`` when given, else server-local.
            user_id: User to remind
            action: Action to execute (default: send_reminder)
            parameters: Additional parameters
            heavy: Mark as heavy work (deferred while resources are pressured)
            weight: Numeric weight; >= HEAVY_WEIGHT_THRESHOLD counts as heavy
            tz: IANA timezone for naive ``due_at`` datetimes
            missed_fire_policy: "fire_now" (late reminders still fire) or
                "skip" (drop them)
            stale_after_s: a reminder older than this is marked "missed"
            overlap_policy: "concurrent" | "skip" | "queue"
            timeout_s: per-execution wall-clock cap (0 = no cap)
            max_attempts: tries before dead-lettering (>= 1)
            retry_base_s: base delay for exponential retry backoff
            nag_every_s: re-fire every N seconds until acknowledged
                (Due-app "auto snooze"); 0 = fire once.  Each nag is a real
                firing (recorded + listener event) until ``max_nags`` or
                :meth:`complete_reminder`.
            max_nags: cap on nag re-fires (0 with nag_every_s set = 1 nag)
            quiet_hours: "23:00-07:00" or ("23:00", "07:00") — a firing
                inside the window is shifted to the window end (Do Not
                Disturb), recorded, and a ``deferred`` event fires.

        Returns:
            Reminder object
        """
        task_id = new_id("reminder")
        parameters = parameters or {}
        parameters.setdefault("text", text)
        parameters.setdefault("user_id", user_id)
        tz = _validate_tz(tz)
        missed_fire_policy = _validate_policy(
            missed_fire_policy, MISSED_FIRE_POLICIES, "missed_fire_policy")
        overlap_policy = _validate_policy(
            overlap_policy, OVERLAP_POLICIES, "overlap_policy")
        quiet = _parse_quiet_hours(quiet_hours)
        nag_every_s = max(0.0, float(nag_every_s or 0.0))
        max_nags = max(0, int(max_nags or 0))
        if nag_every_s > 0 and max_nags == 0:
            max_nags = 1
        metadata = {
            "heavy": heavy, "weight": weight, "tz": tz or "",
            "missed_fire_policy": missed_fire_policy,
            "stale_after_s": max(60.0, float(stale_after_s or 3600)),
            "overlap_policy": overlap_policy,
            "timeout_s": max(0.0, float(timeout_s or 0.0)),
            "max_attempts": max(1, int(max_attempts or 1)),
            "retry_base_s": max(5.0, float(retry_base_s or 60.0)),
            "fail_count": 0,
            "nag_every_s": nag_every_s,
            "max_nags": max_nags,
            "nag_count": 0,
            "quiet_hours": list(quiet) if quiet else [],
            "missed_grace_s": (None if missed_grace_s is None
                               else max(0.0, float(missed_grace_s))),
            "resume_shift": bool(resume_shift),
            "pause_on_failure": bool(pause_on_failure),
        }

        if isinstance(due_at, str):
            due_at = _parse_natural_datetime(due_at, tz=tz).timestamp()
        elif isinstance(due_at, datetime):
            due_at = _interpret_naive(due_at, tz).timestamp()

        with self.db.transaction():
            self.db.execute("""
                INSERT INTO scheduled_tasks (task_id, task_type, action, parameters, status, created_at, updated_at, metadata)
                VALUES (?, 'reminder', ?, ?, 'pending', ?, ?, ?)
            """, (task_id, action, json.dumps(parameters), time.time(), time.time(),
                  json.dumps(metadata)))

            self.db.execute("""
                INSERT INTO reminders (task_id, text, due_at, user_id, snooze_count, completed_at)
                VALUES (?, ?, ?, ?, 0, NULL)
            """, (task_id, text, due_at, user_id))

        reminder = Reminder(
            task_id=task_id,
            action=action,
            parameters=parameters,
            metadata=metadata,
            text=text,
            due_at=due_at,
            user_id=user_id,
        )

        _log.info(f"Created reminder: {text} (due: {datetime.fromtimestamp(due_at)})")
        return reminder

    async def complete_reminder(self, task_id: str) -> bool:
        """Mark a reminder completed.  False for unknown / wrong
        type / already-terminal tasks."""
        now = time.time()
        with self.db.transaction():
            cur = self.db.execute(
                "UPDATE scheduled_tasks SET status = 'completed', "
                "updated_at = ? WHERE task_id = ? "
                "AND task_type = 'reminder' AND status IN "
                "('pending','snoozed','paused','parked','running')",
                (now, task_id))
            if not getattr(cur, "rowcount", 0):
                return False
            self.db.execute("""
                UPDATE reminders SET completed_at = ? WHERE task_id = ?
            """, (now, task_id))
        _log.info(f"Completed reminder: {task_id}")
        return True

    async def snooze_reminder(
        self,
        task_id: str,
        minutes: int = 15,
    ) -> bool:
        """Snooze a live reminder.  ``minutes`` must be > 0; terminal
        reminders are never resurrected (False)."""
        if float(minutes) <= 0:
            raise ValueError("snooze minutes must be > 0")
        new_due = time.time() + (float(minutes) * 60)
        now = time.time()
        with self.db.transaction():
            cur = self.db.execute(
                "UPDATE scheduled_tasks SET status = 'snoozed', "
                "updated_at = ? WHERE task_id = ? "
                "AND task_type = 'reminder' AND status IN "
                "('pending','snoozed')", (now, task_id))
            if not getattr(cur, "rowcount", 0):
                return False
            self.db.execute("""
                UPDATE reminders SET due_at = ?, snooze_count = snooze_count + 1 WHERE task_id = ?
            """, (new_due, task_id))
        self._emit("snoozed", {"task_id": task_id, "minutes": minutes,
                               "due_at": new_due})
        _log.info(f"Snoozed reminder {task_id} for {minutes} minutes")
        return True

    async def list_reminders(
        self,
        user_id: str,
        *,
        include_completed: bool = False,
    ) -> list[Reminder]:
        """List reminders for a user."""
        query = """
            SELECT t.*, r.* FROM scheduled_tasks t
            JOIN reminders r ON t.task_id = r.task_id
            WHERE r.user_id = ?
        """
        params: list[Any] = [user_id]

        if not include_completed:
            query += " AND t.status IN ('pending', 'snoozed')"

        query += " ORDER BY r.due_at ASC"

        rows = self.db.query(query, params)

        reminders = []
        for row in rows:
            reminders.append(Reminder(
                task_id=row["task_id"],
                action=row["action"],
                parameters=_safe_params(row),
                status=TaskStatus(row["status"]),
                text=row["text"],
                due_at=row["due_at"],
                user_id=row["user_id"],
                snooze_count=row["snooze_count"],
                completed_at=row["completed_at"],
            ))

        return reminders

    # ── Event Hooks ──────────────────────────────────────────────────────────

    async def create_event_hook(
        self,
        event_type: str,
        conditions: dict[str, Any],
        action: str,
        parameters: dict[str, Any] | None = None,
        *,
        max_triggers: int | None = None,
        heavy: bool = False,
        weight: float = 0.0,
        timeout_s: float = 0.0,
        max_attempts: int = 1,
        overlap_policy: str = "skip",
        cooldown_s: float = 0.0,
        cooldown_on: str = "attempt",
        pause_on_failure: bool = False,
    ) -> EventHook:
        """Create an event hook.

        Args:
            event_type: Event type to listen for
            conditions: Conditions that must match.  Bare values mean
                equality (``{"kind": "email"}``); dict values select a
                predicate operator — ``eq``/``ne``/``gt``/``gte``/``lt``/
                ``lte``/``contains``/``icontains``/``in``/``nin``/
                ``startswith``/``endswith``/``regex``
                (``{"price": {"lt": 100}}``).  Keys support dotted paths
                (``{"user.tier": "pro"}``).
            action: Action to execute when triggered
            parameters: Action parameters
            max_triggers: Maximum triggers (None = unlimited)
            heavy: Mark as heavy work (deferred while resources are pressured)
            weight: Numeric weight; >= HEAVY_WEIGHT_THRESHOLD counts as heavy
            timeout_s: per-execution wall-clock cap (0 = no cap)
            max_attempts: failures before dead-lettering (>= 1)
            overlap_policy: "concurrent" | "skip" | "queue" when a previous
                hook run is still in flight
            cooldown_s: debounce — at most one firing per this many seconds;
                excess triggers are recorded as throttled (never silently
                dropped)

        Returns:
            EventHook object
        """
        task_id = new_id("hook")
        parameters = parameters or {}
        overlap_policy = _validate_policy(
            overlap_policy, OVERLAP_POLICIES, "overlap_policy")
        cooldown_on = _validate_policy(
            cooldown_on, frozenset({"attempt", "success"}), "cooldown_on")
        metadata = {
            "heavy": heavy, "weight": weight,
            "cooldown_on": cooldown_on,
            "pause_on_failure": bool(pause_on_failure),
            "timeout_s": max(0.0, float(timeout_s or 0.0)),
            "max_attempts": max(1, int(max_attempts or 1)),
            "overlap_policy": overlap_policy,
            "cooldown_s": max(0.0, float(cooldown_s or 0.0)),
            "last_trigger_ts": 0.0,
            "fail_count": 0,
        }

        with self.db.transaction():
            self.db.execute("""
                INSERT INTO scheduled_tasks (task_id, task_type, action, parameters, status, created_at, updated_at, metadata)
                VALUES (?, 'event_hook', ?, ?, 'pending', ?, ?, ?)
            """, (task_id, action, json.dumps(parameters), time.time(), time.time(),
                  json.dumps(metadata)))

            self.db.execute("""
                INSERT INTO event_hooks (task_id, event_type, conditions, trigger_count, max_triggers)
                VALUES (?, ?, ?, 0, ?)
            """, (task_id, event_type, json.dumps(conditions), max_triggers))

        hook = EventHook(
            task_id=task_id,
            action=action,
            parameters=parameters,
            metadata=metadata,
            event_type=event_type,
            conditions=conditions,
            max_triggers=max_triggers,
        )

        _log.info(f"Created event hook: {event_type} -> {action}")
        return hook

    async def trigger_event(
        self,
        event_type: str,
        event_data: dict[str, Any],
    ) -> list[str]:
        """Trigger an event and fire matching hooks.

        Args:
            event_type: Event type
            event_data: Event data

        Returns:
            List of triggered hook IDs
        """
        # Find matching hooks
        rows = self.db.query("""
            SELECT h.*, t.action, t.parameters, t.metadata, t.fail_count,
                   t.status FROM event_hooks h
            JOIN scheduled_tasks t ON h.task_id = t.task_id
            WHERE h.event_type = ? AND t.status = 'pending'
        """, (event_type,))

        triggered = []
        now = time.time()

        for row in rows:
            row = dict(row)
            try:
                conditions = json.loads(row["conditions"] or "{}")
                if not isinstance(conditions, dict):
                    raise CorruptTaskError("conditions JSON is not an object")
                parameters = self._params(row)
            except CorruptTaskError as exc:
                self._quarantine(row["task_id"], str(exc), "event")
                continue
            except (ValueError, TypeError) as exc:
                self._quarantine(row["task_id"],
                                 f"corrupt conditions JSON: {exc}", "event")
                continue
            if not evaluate_conditions(conditions, event_data or {}):
                continue
            task_id = row["task_id"]
            meta = self._row_metadata(row)
            # cooldown debounce: at most one firing per window
            cooldown = max(0.0, float(meta.get("cooldown_s") or 0.0))
            last_ts = float(meta.get("last_trigger_ts") or 0.0)
            if cooldown > 0 and last_ts and now - last_ts < cooldown:
                wait = int(cooldown - (now - last_ts))
                self._record_run(
                    task_id, now, 0.0, False,
                    f"throttled: cooldown {cooldown:g}s "
                    f"({wait}s remaining)", "event", status="throttled")
                self._emit("throttled", {"task_id": task_id,
                                         "action": row["action"],
                                         "event_type": event_type,
                                         "cooldown_s": cooldown,
                                         "retry_in_s": wait})
                _log.info("hook %s throttled (cooldown %ds)",
                          task_id, wait)
                continue
            if self._overlap_decision(task_id, meta) != "run":
                _log.info("hook %s skipped (overlap)", task_id)
                continue
            action = row["action"]
            if action not in self._action_handlers:
                self._park(task_id, action, "event")
                continue
            timeout_s = self._job_timeout_s(meta)
            # Event data delivery: only into parameters the handler
            # declares (event_data/event/_event or **kwargs), or an
            # explicit placeholder in the stored parameters.
            parameters = dict(parameters)
            handler = self._action_handlers.get(action)
            try:
                sig = inspect.signature(handler) if handler else None
                names = set(sig.parameters) if sig else set()
                variadic = bool(sig) and any(
                    q.kind is inspect.Parameter.VAR_KEYWORD
                    for q in sig.parameters.values())
            except (TypeError, ValueError):
                names, variadic = set(), False
            for key in ("event_data", "event", "_event"):
                if key in parameters and parameters[key] is None:
                    parameters[key] = dict(event_data or {})
                elif key in names or (variadic and key == "event_data"):
                    parameters.setdefault(key, dict(event_data or {}))
            if "event_type" in names:
                parameters.setdefault("event_type", event_type)
            concurrent = str(meta.get("overlap_policy")
                             or "skip") == "concurrent"
            token = self._claim(task_id, ("pending",),
                                concurrent=concurrent,
                                status_running=False)
            if token is None:
                continue
            if str(meta.get("cooldown_on") or "attempt") == "attempt" \
                    and cooldown > 0:
                self._write_meta(task_id, {"last_trigger_ts": time.time()})
            started = time.time()
            self._mark_flight(task_id, True)
            try:
                await self._run_guarded(action, parameters, timeout_s)
            except MissingHandlerError:
                self._mark_flight(task_id, False)
                self._release_claim(task_id, token)
                self._park(task_id, action, "event")
                continue
            except JobAbandonedError as exc:
                seconds = time.time() - started
                self._mark_flight(task_id, False)
                self._record_run(task_id, started, seconds, False,
                                 f"abandoned: {str(exc)[:300]}", "event",
                                 status="abandoned")
                self._emit("abandoned", {"task_id": task_id,
                                         "action": action,
                                         "error": str(exc)[:300]})
                self._release_claim(task_id, token)
                continue
            except Exception as exc:  # noqa: BLE001
                seconds = time.time() - started
                self._mark_flight(task_id, False)
                self._record_run(task_id, started, seconds, False,
                                 f"hook failed: {str(exc)[:300]}", "event")
                fail_count = self._fail_count(row, meta) + 1
                max_attempts = max(1, int(meta.get("max_attempts") or 1))
                if meta.get("pause_on_failure"):
                    with self.db.transaction():
                        self.db.execute(
                            "UPDATE scheduled_tasks SET status = 'paused', "
                            "paused_at = ?, last_error = ?, updated_at = ? "
                            "WHERE task_id = ?",
                            (time.time(), str(exc)[:500], time.time(),
                             task_id))
                    self._persist_fail_count(task_id, fail_count)
                    self._write_meta(task_id, {"paused_at": time.time()})
                    self._emit("failed", {"task_id": task_id,
                                          "action": action,
                                          "fail_count": fail_count,
                                          "paused": True,
                                          "error": str(exc)[:300]})
                    self._release_claim(task_id, token)
                    continue
                if fail_count >= max_attempts:
                    with self.db.transaction():
                        self.db.execute(
                            "UPDATE scheduled_tasks SET status = 'dead', "
                            "updated_at = ? WHERE task_id = ?",
                            (time.time(), task_id))
                    self._emit("dead", {"task_id": task_id, "action": action,
                                        "fail_count": fail_count,
                                        "error": str(exc)[:300]})
                    _log.error("hook %s dead-lettered after %d failures",
                               task_id, fail_count)
                else:
                    self._persist_fail_count(task_id, fail_count)
                    self._emit("failed", {"task_id": task_id, "action": action,
                                          "fail_count": fail_count,
                                          "error": str(exc)[:300]})
                self._release_claim(task_id, token)
                continue
            seconds = time.time() - started
            self._mark_flight(task_id, False)
            meta_patch: dict[str, Any] = {}
            if str(meta.get("cooldown_on") or "attempt") == "success":
                meta_patch["last_trigger_ts"] = time.time()
            if self._fail_count(row, meta):
                meta_patch["fail_count"] = 0
            if meta_patch:
                self._write_meta(task_id, meta_patch)
            self._release_claim(task_id, token)
            self._record_run(task_id, started, seconds, True,
                             f"event {event_type}", "event")

            # Update trigger count
            with self.db.transaction():
                self.db.execute("""
                    UPDATE event_hooks SET trigger_count = trigger_count + 1 WHERE task_id = ?
                """, (task_id,))

                # Check if max triggers reached
                if row["max_triggers"] and (row["trigger_count"] + 1) >= row["max_triggers"]:
                    self.db.execute("""
                        UPDATE scheduled_tasks SET status = 'completed' WHERE task_id = ?
                    """, (task_id,))

            triggered.append(task_id)
            self._emit("fired", {"task_id": task_id, "action": action,
                                 "seconds": round(seconds, 2),
                                 "event_type": event_type})
            _log.info(f"Triggered event hook: {task_id}")

        return triggered

    # ── One-Time Tasks ───────────────────────────────────────────────────────

    async def schedule_once(
        self,
        task_id: str | None,
        run_at: datetime | float | str,
        action: str,
        parameters: dict[str, Any] | None = None,
        *,
        heavy: bool = False,
        weight: float = 0.0,
        tz: str | None = None,
        missed_fire_policy: str = "fire_now",
        stale_after_s: float = 3600,
        overlap_policy: str = "skip",
        timeout_s: float = 0.0,
        max_attempts: int = 1,
        retry_base_s: float = 60.0,
        quiet_hours: Any = None,
        missed_grace_s: float | None = None,
        resume_shift: bool = True,
        pause_on_failure: bool = False,
    ) -> ScheduledTask:
        """Schedule a one-time task.

        Args:
            task_id: Unique task ID
            run_at: When to run — a datetime, unix timestamp, or natural
                language ("in 20 minutes", "tomorrow at 8am").  Naive
                datetimes are interpreted in ``tz``.
            action: Action to execute
            parameters: Action parameters
            heavy: Mark as heavy work (deferred while resources are pressured)
            weight: Numeric weight; >= HEAVY_WEIGHT_THRESHOLD counts as heavy
            tz: IANA timezone for naive ``run_at`` datetimes
            missed_fire_policy: "fire_now" or "skip" when the time passed
                while down
            stale_after_s: older than this → marked "missed"
            overlap_policy: "concurrent" | "skip" | "queue"
            timeout_s: per-execution wall-clock cap (0 = no cap)
            max_attempts: tries before dead-lettering (>= 1)
            retry_base_s: base delay for exponential retry backoff
            quiet_hours: "23:00-07:00" or ("23:00", "07:00") — a firing
                inside the window is shifted to the window end.

        Returns:
            ScheduledTask object

        Raises:
            ValueError: bad time/policy, or ``task_id`` already exists.
        """
        task_id = task_id or new_id("task")
        self._raise_if_exists(task_id)
        parameters = parameters or {}
        tz = _validate_tz(tz)
        missed_fire_policy = _validate_policy(
            missed_fire_policy, MISSED_FIRE_POLICIES, "missed_fire_policy")
        overlap_policy = _validate_policy(
            overlap_policy, OVERLAP_POLICIES, "overlap_policy")
        quiet = _parse_quiet_hours(quiet_hours)

        if isinstance(run_at, str):
            run_at = _parse_natural_datetime(run_at, tz=tz).timestamp()
        elif isinstance(run_at, datetime):
            run_at = _interpret_naive(run_at, tz).timestamp()

        metadata = {
            "run_at": run_at, "heavy": heavy, "weight": weight, "tz": tz or "",
            "missed_fire_policy": missed_fire_policy,
            "stale_after_s": max(60.0, float(stale_after_s or 3600)),
            "overlap_policy": overlap_policy,
            "timeout_s": max(0.0, float(timeout_s or 0.0)),
            "max_attempts": max(1, int(max_attempts or 1)),
            "retry_base_s": max(5.0, float(retry_base_s or 60.0)),
            "fail_count": 0,
            "quiet_hours": list(quiet) if quiet else [],
            "missed_grace_s": (None if missed_grace_s is None
                               else max(0.0, float(missed_grace_s))),
            "resume_shift": bool(resume_shift),
            "pause_on_failure": bool(pause_on_failure),
        }
        with self.db.transaction():
            self.db.execute("""
                INSERT INTO scheduled_tasks (task_id, task_type, action, parameters, status, created_at, updated_at, metadata)
                VALUES (?, 'one_time', ?, ?, 'pending', ?, ?, ?)
            """, (task_id, action, json.dumps(parameters), time.time(), time.time(),
                  json.dumps(metadata)))

        task = ScheduledTask(
            task_id=task_id,
            task_type="one_time",
            action=action,
            parameters=parameters,
            metadata=metadata,
        )

        _log.info(f"Scheduled one-time task: {task_id} at {datetime.fromtimestamp(run_at)}")
        return task

    # ── Task management (unified across types) ───────────────────────────────

    def _hydrate(self, row: dict[str, Any]) -> ScheduledTask:
        """scheduled_tasks row → CronJob / Reminder / EventHook / ScheduledTask."""
        meta = self._row_metadata(row)
        try:
            params = json.loads(row.get("parameters") or "{}")
        except (ValueError, TypeError):
            params = {}
        if not isinstance(params, dict):
            params = {}
        base: dict[str, Any] = {
            "task_id": row["task_id"],
            "action": row.get("action") or "",
            "parameters": params,
            "status": _task_status(row.get("status")),
            "metadata": meta,
            "created_at": float(row.get("created_at") or 0.0),
            "updated_at": float(row.get("updated_at") or 0.0),
        }
        ttype = row.get("task_type")
        if ttype == "cron":
            c = self.db.query_one(
                "SELECT * FROM cron_jobs WHERE task_id = ?",
                (row["task_id"],)) or {}
            return CronJob(
                **base, cron_expr=c.get("cron_expr") or "",
                next_run=float(c.get("next_run") or 0.0),
                last_run=c.get("last_run"),
                run_count=int(c.get("run_count") or 0),
                max_runs=c.get("max_runs"), goal_id=c.get("goal_id"))
        if ttype == "reminder":
            r = self.db.query_one(
                "SELECT * FROM reminders WHERE task_id = ?",
                (row["task_id"],)) or {}
            return Reminder(
                **base, text=r.get("text") or "",
                due_at=float(r.get("due_at") or 0.0),
                user_id=r.get("user_id") or "",
                snooze_count=int(r.get("snooze_count") or 0),
                completed_at=r.get("completed_at"))
        if ttype == "event_hook":
            h = self.db.query_one(
                "SELECT * FROM event_hooks WHERE task_id = ?",
                (row["task_id"],)) or {}
            try:
                conds = json.loads(h.get("conditions") or "{}")
            except (ValueError, TypeError):
                conds = {}
            return EventHook(
                **base, event_type=h.get("event_type") or "",
                conditions=conds if isinstance(conds, dict) else {},
                trigger_count=int(h.get("trigger_count") or 0),
                max_triggers=h.get("max_triggers"))
        base["task_type"] = ttype or "one_time"
        return ScheduledTask(**base)

    async def get_task(self, task_id: str) -> ScheduledTask | None:
        """Fetch any task by id — cron, reminder, event hook, or one-time."""
        row = self.db.query_one(
            "SELECT * FROM scheduled_tasks WHERE task_id = ?", (task_id,))
        return self._hydrate(dict(row)) if row else None

    async def list_tasks(self, *, active_only: bool = True,
                         task_type: str | None = None,
                         ) -> list[ScheduledTask]:
        """List tasks across all types, newest first.

        ``active_only`` keeps pending/paused/snoozed; ``task_type`` filters
        to one of "cron" | "reminder" | "event_hook" | "one_time".
        """
        rows = self.db.query(
            "SELECT * FROM scheduled_tasks ORDER BY created_at DESC")
        out: list[ScheduledTask] = []
        for r in rows:
            r = dict(r)
            if task_type and r.get("task_type") != task_type:
                continue
            if active_only and r.get("status") not in (
                    "pending", "paused", "snoozed", "parked",
                    "quarantined", "running"):
                continue
            out.append(self._hydrate(r))
        return out

    def _delete_task_sync(self, task_id: str) -> bool:
        row = self.db.query_one(
            "SELECT task_type FROM scheduled_tasks WHERE task_id = ?",
            (task_id,))
        if not row:
            return False
        table = {"cron": "cron_jobs", "reminder": "reminders",
                 "event_hook": "event_hooks"}.get(row["task_type"])
        with self.db.transaction():
            if table:
                self.db.execute(
                    f"DELETE FROM {table} WHERE task_id = ?", (task_id,))
            self.db.execute(
                "DELETE FROM task_runs WHERE task_id = ?", (task_id,))
            self.db.execute(
                "DELETE FROM scheduled_tasks WHERE task_id = ?", (task_id,))
        # In-memory registries must not outlive the task row.
        if hasattr(self, "_deferrals"):
            self._deferrals.pop(task_id, None)
        if hasattr(self, "_overlap_recorded"):
            self._overlap_recorded = {
                key for key in self._overlap_recorded
                if key[0] != task_id}
        _log.info("Deleted task: %s", task_id)
        return True

    async def delete_task(self, task_id: str) -> bool:
        """Delete a task and its run history.  Returns False when unknown."""
        return self._delete_task_sync(task_id)

    async def update_task(self, task_id: str, *,
                          action: str | None = None,
                          parameters: dict[str, Any] | None = None) -> bool:
        """Change a task's action and/or parameters.  Schedule untouched."""
        row = self.db.query_one(
            "SELECT task_id, action, parameters FROM scheduled_tasks "
            "WHERE task_id = ?", (task_id,))
        if not row:
            return False
        new_action = action if action is not None else row["action"]
        new_params = (parameters if parameters is not None
                      else json.loads(row["parameters"] or "{}"))
        with self.db.transaction():
            self.db.execute(
                "UPDATE scheduled_tasks SET action = ?, parameters = ?, "
                "updated_at = ? WHERE task_id = ?",
                (new_action, json.dumps(new_params), time.time(), task_id))
        return True

    def prune_terminal(self, older_than_s: float = 30 * 86400) -> int:
        """Delete terminal tasks (completed/cancelled/missed/dead) older
        than ``older_than_s`` — the K8s ``ttlSecondsAfterFinished`` /
        history-limit gold.  Run history goes with them.  Returns the
        number of tasks removed.  Never raises."""
        try:
            cutoff = time.time() - max(0.0, float(older_than_s))
            rows = self.db.query(
                "SELECT task_id FROM scheduled_tasks "
                "WHERE status IN ('completed', 'cancelled', 'missed', 'dead') "
                "AND updated_at < ?",
                (cutoff,))
            n = 0
            for r in rows:
                if self._delete_task_sync(r["task_id"]):
                    n += 1
            if n:
                _log.info("pruned %d terminal task(s)", n)
            return n
        except Exception:  # noqa: BLE001 - pruning is housekeeping
            _log.debug("prune_terminal failed", exc_info=True)
            return 0

    def preview(self, task_id: str, n: int = 5) -> list[float]:
        """Next ``n`` firing timestamps (unix) for a task.

        Cron/RRULE jobs expand their recurrence (skip-dates applied;
        jitter NOT applied — preview shows nominal times).  Reminders and
        one-time tasks return their single due time while still pending.
        Event hooks are event-driven → ``[]``.  ``[]`` when unknown.
        """
        n = max(1, min(int(n or 5), 100))
        row = self.db.query_one(
            "SELECT * FROM scheduled_tasks WHERE task_id = ?", (task_id,))
        if not row:
            return []
        row = dict(row)
        meta = self._row_metadata(row)
        ttype = row.get("task_type")
        if ttype == "cron":
            c = self.db.query_one(
                "SELECT * FROM cron_jobs WHERE task_id = ?", (task_id,)) or {}
            expr = c.get("cron_expr") or ""
            if not expr:
                return []
            cron_row = {"cron_expr": expr, "task_id": task_id,
                        "created_at": row.get("created_at")}
            out: list[float] = []
            cursor = time.time()
            for _ in range(n):
                nxt = self._next_valid(cron_row, meta, cursor,
                                       apply_jitter=False)
                if nxt is None:
                    break
                out.append(nxt)
                cursor = nxt
            return out
        if ttype == "reminder":
            r = self.db.query_one(
                "SELECT due_at FROM reminders WHERE task_id = ?",
                (task_id,)) or {}
            if row.get("status") in ("pending", "snoozed") and r.get("due_at"):
                return [float(r["due_at"])]
            return []
        if ttype == "one_time":
            run_at = float(meta.get("run_at") or 0.0)
            if row.get("status") == "pending" and run_at:
                return [run_at]
            return []
        return []

    async def describe(self, task_id: str) -> str | None:
        """Chat-ready one-line summary of a task.

        e.g. ``"⏰ Every weekday at 9:00 AM · Africa/Lagos · next: today
        9:00 AM"``.  Returns None when the task doesn't exist.
        """
        task = await self.get_task(task_id)
        if task is None:
            return None
        meta = task.metadata or {}
        tz = meta.get("tz") or None
        status = (f" [{task.status.value}]"
                  if task.status != TaskStatus.PENDING else "")
        if isinstance(task, CronJob):
            try:
                if meta.get("recurrence") == "rrule":
                    sched = _describe_rrule(task.cron_expr)
                else:
                    sched = _describe_cron(task.cron_expr)
            except ValueError:
                sched = task.cron_expr
            nxt = (f" · next: {_fmt_next(task.next_run, tz)}"
                   if task.next_run else "")
            tzs = f" · {tz}" if tz else ""
            return f"⏰ {sched}{tzs}{nxt}{status}"
        if isinstance(task, Reminder):
            return (f"🔔 Reminder: {task.text} · "
                    f"due {_fmt_next(task.due_at, tz)}{status}")
        if isinstance(task, EventHook):
            return f"⚡ Hook: {task.event_type} → {task.action}{status}"
        run_at = float(meta.get("run_at") or 0.0)
        when = f" · at {_fmt_next(run_at, tz)}" if run_at else ""
        return f"📋 One-time: {task.action}{when}{status}"

    async def run_now(self, task_id: str, *,
                      force: bool = False) -> bool:
        """Manually fire a task's action right now (Quartz ``triggerJob``).

        The schedule is untouched — a cron job's ``next_run`` is NOT
        advanced and a reminder is NOT completed.  Goes through the
        guarded path (timeout + registered-handler check), records a
        ``manual`` run, emits ``fired``.  Returns False when unknown.
        A manual firing claims the task first so it cannot overlap
        a tick firing of the same task; ``force=True`` is the
        owner's explicit override and fires regardless.
        """
        row = self.db.query_one(
            "SELECT * FROM scheduled_tasks WHERE task_id = ?", (task_id,))
        if not row:
            return False
        row = dict(row)
        meta = self._row_metadata(row)
        action = row["action"]
        try:
            parameters = self._params(row)
        except CorruptTaskError as exc:
            self._quarantine(task_id, str(exc), "manual")
            return False
        if action not in self._action_handlers:
            self._park(task_id, action, "manual")
            return False
        timeout_s = self._job_timeout_s(meta)
        token = None
        if not force:
            with self._flight_lock:
                in_flight = task_id in self._in_flight
            if in_flight:
                self._record_run(
                    task_id, time.time(), 0.0, False,
                    "manual run refused: task already in flight "
                    "(force=True overrides)", "manual",
                    status="skipped")
                return False
            token = self._claim(
                task_id,
                ("pending", "snoozed", "paused", "parked", "dead",
                 "completed", "missed"),
                status_running=False)
            if token is None:
                self._record_run(
                    task_id, time.time(), 0.0, False,
                    "manual run refused: task already claimed/"
                    "running (force=True overrides)", "manual",
                    status="skipped")
                return False
        started = time.time()
        with self._flight_lock:
            self._in_flight.add(task_id)
        try:
            await self._run_guarded(action, parameters, timeout_s)
        except JobAbandonedError as exc:
            seconds = time.time() - started
            self._record_run(task_id, started, seconds, False,
                             f"abandoned: {str(exc)[:300]}", "manual",
                             status="abandoned")
            self._emit("abandoned", {"task_id": task_id, "action": action,
                                     "manual": True,
                                     "error": str(exc)[:300]})
            return False
        except Exception as exc:  # noqa: BLE001
            seconds = time.time() - started
            self._record_run(task_id, started, seconds, False,
                             f"manual run failed: {str(exc)[:300]}",
                             "manual")
            self._emit("failed", {"task_id": task_id, "action": action,
                                  "manual": True, "error": str(exc)[:300]})
            return False
        finally:
            with self._flight_lock:
                self._in_flight.discard(task_id)
            self._release_claim(task_id, token)
        seconds = time.time() - started
        self._record_run(task_id, started, seconds, True, "manual run",
                         "manual")
        self._emit("fired", {"task_id": task_id, "action": action,
                             "seconds": round(seconds, 2), "manual": True})
        _log.info("manual run: %s", task_id)
        return True

    async def add_skip_dates(self, task_id: str, dates: Any) -> CronJob | None:
        """Add dates a cron/rrule job never fires on; recomputes next_run."""
        job = await self.get_cron(task_id)
        if job is None:
            return None
        skips = sorted(set(job.metadata.get("skip_dates") or [])
                       | set(_normalize_skip_dates(dates)))
        meta = {**job.metadata, "skip_dates": skips}
        self._write_meta(task_id, {"skip_dates": skips})
        nxt = self._next_valid(
            {"cron_expr": job.cron_expr, "task_id": task_id,
             "created_at": job.created_at},
            meta, time.time())
        with self.db.transaction():
            if nxt is None:
                self.db.execute(
                    "UPDATE scheduled_tasks SET status = 'completed', "
                    "updated_at = ? WHERE task_id = ?",
                    (time.time(), task_id))
            else:
                self.db.execute(
                    "UPDATE cron_jobs SET next_run = ? WHERE task_id = ?",
                    (nxt, task_id))
        return await self.get_cron(task_id)

    async def remove_skip_dates(self, task_id: str, dates: Any) -> CronJob | None:
        """Remove dates from a job's skip list; recomputes next_run."""
        job = await self.get_cron(task_id)
        if job is None:
            return None
        skips = sorted(set(job.metadata.get("skip_dates") or [])
                       - set(_normalize_skip_dates(dates)))
        meta = {**job.metadata, "skip_dates": skips}
        self._write_meta(task_id, {"skip_dates": skips})
        nxt = self._next_valid(
            {"cron_expr": job.cron_expr, "task_id": task_id,
             "created_at": job.created_at},
            meta, time.time())
        with self.db.transaction():
            if nxt is not None:
                self.db.execute(
                    "UPDATE cron_jobs SET next_run = ? WHERE task_id = ?",
                    (nxt, task_id))
        return await self.get_cron(task_id)

    # ── Worker ───────────────────────────────────────────────────────────────

    def start(self, *, catch_up: bool = True) -> None:
        """Start the worker.  Stale running claims are recovered
        first; catch-up runs in the worker thread so boot never
        blocks on missed tasks.  Each start bumps the generation
        so a zombie loop cannot double-tick."""
        if self._running and self._worker_thread is not None \
                and self._worker_thread.is_alive():
            return
        if self._worker_thread is not None \
                and self._worker_thread.is_alive():
            # Previous worker still stopping (join timed out) or a
            # zombie loop from an earlier generation: spawning a
            # second would double-fire every due task.
            _log.warning("scheduler: previous worker still alive; "
                         "not starting a second one")
            return
        self._recover_stale_running()
        self._generation = getattr(self, "_generation", 0) + 1
        generation = self._generation
        self._stopping = False
        self._running = True
        self._started_at = time.time()
        try:
            self._worker_thread = threading.Thread(
                target=self._worker_loop, args=(generation, catch_up),
                daemon=True, name="user-scheduler")
            self._worker_thread.start()
        except Exception as exc:  # noqa: BLE001 - never strand _running
            # Thread starvation at boot: reset to a clean not-running
            # state so health tells the truth and a later start()
            # can retry, instead of raising into boot with _running
            # latched True on a thread that never ran.
            self._worker_thread = None
            self._running = False
            self._started_at = None
            self._stopping = True
            record_failure("scheduler.start_thread", exc)
            _log.error("Scheduler worker start failed "
                       "(thread starvation): %s", exc)
            return
        self._start_tick_watchdog()
        _log.info("Scheduler worker started")

    def stop(self, timeout: float = 5.0) -> None:
        """Stop the worker (bounded join; generation bump makes a
        wedged loop exit after its current tick)."""
        self._stopping = True
        self._generation = getattr(self, "_generation", 0) + 1
        self._running = False
        lanes = getattr(self, "_lanes", None)
        if lanes is not None:
            self._lanes = None
            try:
                lanes.shutdown(wait=False)
            except Exception as exc:  # noqa: BLE001
                record_failure("scheduler.lanes_shutdown", exc)
        self._stop_tick_watchdog()
        thread = self._worker_thread
        if thread is not None \
                and thread is not threading.current_thread():
            thread.join(timeout=max(0.0, float(timeout)))
            if thread.is_alive():
                _log.warning(
                    "scheduler: worker did not stop within %ss; "
                    "it keeps its reference so start() cannot "
                    "spawn a twin", timeout)
                return
            self._worker_thread = None
        self._started_at = None
        _log.info("Scheduler worker stopped")

    def _due_batches(self, kind: str, now: float, *,
                     failure_label: str, tick: bool = False):
        """Yield due rows for ``kind`` in bounded keyset batches.

        Kinds: ``cron`` (next_run), ``reminder`` (due_at),
        ``one_time`` (metadata run_at, filtered in SQL via
        json_extract so future tasks are never materialized — the
        old tick loaded every pending one-time task every second).
        Every row due at ``now`` is yielded exactly once; rows a
        batch reschedules/defers are never revisited.  A query
        failure stops that kind's sweep (recorded, H-25 streak on
        ticks); unvisited rows stay due for the next tick.
        ``due_batch_size=0`` is the explicit one-query opt-out.
        """
        batch = int(getattr(self, "due_batch_size", 128) or 0)
        specs = {
            "cron": (
                "SELECT c.*, t.action, t.parameters, t.metadata, "
                "t.task_type, t.fail_count, t.status, t.created_at "
                "FROM cron_jobs c JOIN scheduled_tasks t "
                "ON c.task_id = t.task_id "
                "WHERE c.next_run <= ? AND t.status = 'pending'",
                "c.next_run", "c.task_id"),
            "reminder": (
                "SELECT r.*, t.action, t.parameters, t.metadata, "
                "t.task_type, t.fail_count, t.status "
                "FROM reminders r JOIN scheduled_tasks t "
                "ON r.task_id = t.task_id "
                "WHERE r.due_at <= ? "
                "AND t.status IN ('pending', 'snoozed')",
                "r.due_at", "r.task_id"),
            "one_time": (
                "SELECT * FROM scheduled_tasks "
                "WHERE task_type = 'one_time' AND status = 'pending' "
                "AND COALESCE(json_extract(metadata, '$.run_at'), 0) "
                "<= ?",
                "COALESCE(json_extract(metadata, '$.run_at'), 0)",
                "task_id"),
        }
        base, when_col, id_col = specs[kind]
        if batch <= 0:
            try:
                yield self.db.query(
                    f"{base} ORDER BY {when_col} ASC, {id_col} ASC",
                    (now,))
            except Exception as exc:  # noqa: BLE001
                self._due_query_error(failure_label, exc, tick=tick)
            return
        cursor_when: float | None = None
        cursor_id = ""
        while True:
            try:
                if cursor_when is None:
                    rows = self.db.query(
                        f"{base} ORDER BY {when_col} ASC, {id_col} ASC "
                        "LIMIT ?", (now, batch))
                else:
                    rows = self.db.query(
                        f"{base} AND ({when_col} > ? OR "
                        f"({when_col} = ? AND {id_col} > ?)) "
                        f"ORDER BY {when_col} ASC, {id_col} ASC LIMIT ?",
                        (now, cursor_when, cursor_when, cursor_id,
                         batch))
            except Exception as exc:  # noqa: BLE001
                if kind == "one_time" and cursor_when is None:
                    # json_extract unavailable / corrupt metadata:
                    # degrade honestly to a task_id-paginated scan
                    # filtering run_at in Python — memory stays
                    # bounded even when the SQL filter cannot run.
                    record_failure(failure_label, exc)
                    yield from self._one_time_scan_batches(now, batch)
                    return
                self._due_query_error(failure_label, exc, tick=tick)
                return
            if not rows:
                return
            yield rows
            last = dict(rows[-1])
            if kind == "cron":
                cursor_when = float(last["next_run"])
            elif kind == "reminder":
                cursor_when = float(last["due_at"])
            else:
                cursor_when = float(
                    self._row_metadata(last).get("run_at") or 0)
            cursor_id = str(last["task_id"])
            if len(rows) < batch:
                return

    def _one_time_scan_batches(self, now: float, batch: int):
        """Fallback one-time sweep: paginate by task_id, filter in
        Python.  Used only when the json_extract filter cannot run."""
        cursor_id = ""
        while True:
            try:
                rows = self.db.query(
                    "SELECT * FROM scheduled_tasks "
                    "WHERE task_type = 'one_time' "
                    "AND status = 'pending' AND task_id > ? "
                    "ORDER BY task_id ASC LIMIT ?",
                    (cursor_id, batch))
            except Exception as exc:  # noqa: BLE001
                record_failure("scheduler.one_time_scan", exc)
                return
            if not rows:
                return
            due = [r for r in rows
                   if float(self._row_metadata(r).get("run_at") or 0)
                   <= now]
            if due:
                yield due
            cursor_id = str(dict(rows[-1])["task_id"])
            if len(rows) < batch:
                return

    def _due_query_error(self, label: str, exc: Exception, *,
                         tick: bool) -> None:
        # H-25: a query failure is not "no jobs due" — the rows were
        # never read, so they stay due and re-queue on the next tick.
        record_failure(label, exc)
        if tick:
            self._tick_errors = getattr(self, "_tick_errors", 0) + 1
            self._tick_query_failures = getattr(
                self, "_tick_query_failures", 0) + 1
            _log.error("scheduler tick: %s query failed (%s, streak %d)",
                       label, type(exc).__name__,
                       self._tick_query_failures)

    # ── parallel firing lanes (wave 3: no serial tick) ───────────────
    def _firing_lanes(self) -> Any:
        """Shared priority lanes, ``max_concurrent`` workers.

        Reminders = INTERACTIVE (owner-facing, time-sensitive),
        cron/one-time tick firings = STANDARD, catch-up = BACKGROUND
        (never occupies the reserved worker on a wide machine; aging
        keeps it from starving).  Same task_id = same lane key, so a
        task's firings stay FIFO and never overlap themselves beyond
        what its overlap policy already decided.
        """
        if not hasattr(self, "_lanes_lock"):
            self._lanes_lock = threading.Lock()
            self._lanes = None
            self._dispatched = {}
            self._dispatched_lock = threading.Lock()
            self.max_concurrent = _legacy_scheduler_width()
        with self._lanes_lock:
            if self._lanes is None:
                from ..core.lanes import PriorityLaneExecutor
                workers = max(1, int(self.max_concurrent))
                self._lanes = PriorityLaneExecutor(
                    workers=workers,
                    interactive_reserve=1 if workers >= 4 else 0,
                    thread_name_prefix="user-sched-job")
            return self._lanes

    def _dispatch_firings(self, items: list[dict[str, Any]], *,
                          wait: bool = True) -> list[bool]:
        """Fire ``items`` in parallel on the lanes; results in order.

        Each item: {kind, fire, row, now, label, priority}.  A hung
        or crashing job occupies only its own lane — every other due
        job fires on schedule (the old tick fired inline, serially,
        so one hung handler wedged the whole scheduler).  With
        ``wait=False`` (worker loop) firings settle in the
        background and the tick returns immediately; dispatched
        task_ids are remembered so later ticks skip those rows
        instead of re-firing them.  Submission is windowed so a
        huge due set cannot materialise unbounded futures.
        """
        if not items:
            return []
        lanes = self._firing_lanes()
        from ..core.lanes import LaneFull

        def _one(item: dict[str, Any]) -> bool:
            row = item["row"]
            self._tick_job = str(row.get("task_id") or "")
            try:
                return bool(asyncio.run(item["fire"](dict(row),
                                                     item["now"])))
            except CorruptTaskError as exc:
                if item.get("quarantine_source"):
                    self._quarantine(row["task_id"], str(exc),
                                     item["quarantine_source"])
                else:
                    self._quarantine(row["task_id"], str(exc))
                return False
            except Exception as exc:  # noqa: BLE001 - one bad job
                self._tick_errors = getattr(
                    self, "_tick_errors", 0) + 1
                record_failure(f"scheduler.{item['label']}", exc)
                _log.exception("%s firing failed: %s",
                               item["kind"], row.get("task_id"))
                return False

        futures: list[Any] = []
        window = max(4, 4 * int(self.max_concurrent))

        def _settle_one() -> None:
            # Wait for ANY outstanding firing, never the oldest:
            # waiting on futures[0] lets one hung job wedge the
            # whole dispatch pipeline while lanes sit free.
            import concurrent.futures as _cf
            outstanding = [f for f in futures if not f.done()]
            if outstanding:
                _cf.wait(outstanding,
                         return_when=_cf.FIRST_COMPLETED)

        for item in items:
            while True:
                try:
                    fut = lanes.submit(
                        _one, item, priority=item["priority"],
                        key=str(item["row"].get("task_id") or ""))
                    break
                except LaneFull:
                    # Backpressure: settle any outstanding firing,
                    # then retry — work defers, never drops, and a
                    # hung firing cannot block submission.
                    if futures:
                        _settle_one()
                    else:  # pragma: no cover - bound > window
                        time.sleep(0.05)
            futures.append(fut)
            with self._dispatched_lock:
                self._dispatched[str(item["row"].get("task_id")
                                     or "")] = fut

            def _forget(_f: Any, tid: str = str(
                    item["row"].get("task_id") or "")) -> None:
                with self._dispatched_lock:
                    if self._dispatched.get(tid) is _f:
                        self._dispatched.pop(tid, None)
            fut.add_done_callback(_forget)
            if wait:
                # Keep at most ``window`` futures outstanding,
                # settling whichever finishes first.
                outstanding = [f for f in futures if not f.done()]
                if len(outstanding) >= window:
                    _settle_one()
        if not wait:
            return [False] * len(items)
        return [bool(f.result()) for f in futures]

    def _already_dispatched(self, task_id: str) -> bool:
        if not hasattr(self, "_dispatched_lock"):
            return False
        with self._dispatched_lock:
            fut = self._dispatched.get(str(task_id))
            return fut is not None and not fut.done()

    def catch_up_on_startup(self) -> list[str]:
        """Fire tasks whose time passed while the scheduler was down.

        Each task goes through its own missed-fire policy (``fire_now``
        coalesces one run; ``skip`` drops it) and staleness bound (older
        than ``stale_after_s`` is marked ``missed``).  Returns the ids of
        tasks that actually fired, in due order.  Due rows page in
        bounded batches; every missed task is still decided in this
        catch-up — now in parallel on the BACKGROUND lane (wave 3:
        catch-up was serial, so one slow missed job delayed every
        other missed job at boot), yielding the reserved worker to
        reminders/manual work and aging so it never starves.
        """
        from ..core.lanes import BACKGROUND, STANDARD
        # Between STANDARD and BACKGROUND (see canonical): yields
        # in queue, ages, never hard-blocked by the reserve.
        catchup_priority = (STANDARD + BACKGROUND) // 2
        now = time.time()
        fired: list[str] = []
        for kind, fire, label in (
                ("cron", self._fire_cron, "catchup_cron"),
                ("reminder", self._fire_reminder, "catchup_reminder"),
                ("one_time", self._fire_task, "catchup_task")):
            for rows in self._due_batches(
                    kind, now,
                    failure_label=f"scheduler.{label}_rows"):
                items = []
                for row in rows:
                    row = dict(row)
                    self._deferrals.pop(row["task_id"], None)
                    if self._already_dispatched(row["task_id"]):
                        continue
                    items.append({
                        "kind": kind, "fire": fire, "row": row,
                        "now": now, "label": label,
                        "priority": catchup_priority,
                        "quarantine_source": "startup"})
                outcomes = self._dispatch_firings(items, wait=True)
                fired.extend(item["row"]["task_id"]
                             for item, ok in zip(items, outcomes) if ok)
        return fired

    def _run_count(self, task_id: str) -> int:
        """task_runs rows for a task (best-effort)."""
        try:
            row = self.db.query_one(
                "SELECT COUNT(*) AS n FROM task_runs WHERE task_id = ?",
                (task_id,))
            return int((row or {}).get("n") or 0)
        except Exception as exc:  # noqa: BLE001
            record_failure("scheduler.run_count", exc)
            return 0

    def health(self) -> dict[str, Any]:
        """Scheduler health snapshot.  Never raises.

        Answers "is my scheduler alive": worker state, task counts by
        status, what's due now, what fires next, what's in flight, recent
        runs, and dead-lettered tasks.  ``ok`` is False when the worker
        died after start or tasks are dead-lettered.
        """
        out: dict[str, Any] = {
            "ok": True,
            "reasons": [],
            "running": self._running,
            "worker_alive": False,
            "started_at": self._started_at,
            "tick_errors": self._tick_errors,
            "tasks": {},
            "due_now": 0,
            "next_task": None,
            "in_flight": [],
            "deferred": {},
            "dead": [],
            "parked": [],
            "quarantined": [],
            "missing_handlers": [],
            "last_tick_at": getattr(self, "_last_tick_at", None),
            "tick_job": getattr(self, "_tick_job", None),
            "tick_age_s": (
                None if getattr(self, "_tick_started_at", None) is None
                else round(time.time()
                           - float(self._tick_started_at), 1)),
            "tick_stall_s": float(getattr(self, "_tick_stall_s", 0) or 0),
            "recent_runs": [],
            "upcoming": [],
            "stale": [],
        }
        try:
            out["worker_alive"] = (self._worker_thread is not None
                                   and self._worker_thread.is_alive())
            if self._started_at and not out["worker_alive"]:
                out["reasons"].append("worker thread died after start()")
            try:
                rows = self.db.query(
                    "SELECT status, COUNT(*) AS n FROM scheduled_tasks "
                    "GROUP BY status")
                out["tasks"] = {r["status"]: r["n"] for r in rows}
            except Exception as exc:  # noqa: BLE001
                record_failure("scheduler.health_tasks", exc)
            now = time.time()
            try:
                row = self.db.query_one(
                    """SELECT t.task_id, t.task_type, c.next_run AS at_ts
                       FROM scheduled_tasks t LEFT JOIN cron_jobs c
                         ON c.task_id = t.task_id
                       WHERE t.status = 'pending' AND t.task_type = 'cron'
                         AND c.next_run IS NOT NULL
                       ORDER BY c.next_run ASC LIMIT 1""")
                if row:
                    out["next_task"] = {
                        "task_id": row["task_id"], "kind": "cron",
                        "in_s": max(0, round(float(row["at_ts"]) - now)),
                    }
                    out["due_now"] = sum(
                        1 for r in self.db.query(
                            "SELECT c.task_id FROM cron_jobs c JOIN "
                            "scheduled_tasks t ON t.task_id = c.task_id "
                            "WHERE c.next_run <= ? AND c.next_run > 0 "
                            "AND t.status = 'pending'", (now,)))
            except Exception as exc:  # noqa: BLE001
                record_failure("scheduler.health_due_now", exc)
            with self._flight_lock:
                out["in_flight"] = sorted(self._in_flight)
            out["max_concurrent"] = int(
                getattr(self, "max_concurrent", 0) or 0)
            lanes = getattr(self, "_lanes", None)
            out["lanes"] = lanes.stats() if lanes is not None else None
            with getattr(self, "_dispatched_lock",
                         threading.Lock()):
                out["dispatched"] = sorted(
                    getattr(self, "_dispatched", {}) or {})
            out["deferred"] = dict(self._deferrals)
            # upcoming: next 5 firings across cron / reminder / one-time
            try:
                upcoming: list[dict[str, Any]] = []
                for r in self.db.query(
                        "SELECT t.task_id, t.task_type, c.next_run AS at_ts "
                        "FROM scheduled_tasks t JOIN cron_jobs c "
                        "ON c.task_id = t.task_id "
                        "WHERE t.status = 'pending' ORDER BY c.next_run ASC "
                        "LIMIT 5"):
                    upcoming.append({"task_id": r["task_id"], "kind": "cron",
                                     "at": float(r["at_ts"]),
                                     "in_s": max(0, int(float(r["at_ts"])
                                                        - now))})
                for r in self.db.query(
                        "SELECT t.task_id, r.due_at AS at_ts FROM "
                        "scheduled_tasks t JOIN reminders r "
                        "ON r.task_id = t.task_id "
                        "WHERE t.status IN ('pending', 'snoozed') "
                        "ORDER BY r.due_at ASC LIMIT 5"):
                    upcoming.append({"task_id": r["task_id"],
                                     "kind": "reminder",
                                     "at": float(r["at_ts"]),
                                     "in_s": max(0, int(float(r["at_ts"])
                                                        - now))})
                upcoming.sort(key=lambda e: e["at"])
                out["upcoming"] = upcoming[:5]
            except Exception as exc:  # noqa: BLE001
                record_failure("scheduler.health_upcoming", exc)
            # stale: elapsed-silence heuristic.  A job can show a healthy
            # *future* next_run while nothing actually executes (the trigger
            # keeps advancing); the signal that catches it is silence vs
            # the job's own cadence: no firing for 2x the last interval.
            try:
                stale = []
                for r in self.db.query(
                        "SELECT t.task_id, c.next_run, c.last_run FROM "
                        "scheduled_tasks t JOIN cron_jobs c "
                        "ON c.task_id = t.task_id "
                        "WHERE t.status = 'pending' AND c.last_run IS NOT "
                        "NULL LIMIT 50"):
                    cadence = float(r["next_run"]) - float(r["last_run"])
                    silence = now - float(r["last_run"])
                    if cadence > 0 and silence > 2 * cadence:
                        stale.append({
                            "task_id": r["task_id"],
                            "silence_s": int(silence),
                            "cadence_s": int(cadence),
                        })
                out["stale"] = stale[:10]
                if stale:
                    out["reasons"].append(
                        f"{len(stale)} cron job(s) silent beyond 2x cadence")
            except Exception as exc:  # noqa: BLE001
                record_failure("scheduler.health_stale", exc)
            try:
                dead = self.db.query(
                    "SELECT task_id, action, updated_at FROM scheduled_tasks "
                    "WHERE status = 'dead' ORDER BY updated_at DESC LIMIT 10")
                out["dead"] = [
                    {"task_id": r["task_id"], "action": r["action"],
                     "since": r["updated_at"]} for r in dead]
                if out["dead"]:
                    out["reasons"].append(
                        f"{len(out['dead'])} task(s) dead-lettered")
            except Exception as exc:  # noqa: BLE001
                record_failure("scheduler.health_dead", exc)
            try:
                runs = self.db.query(
                    "SELECT task_id, started_at, ok, result, trigger_source "
                    "FROM task_runs ORDER BY started_at DESC LIMIT 5")
                out["recent_runs"] = [
                    {"task_id": r["task_id"], "ok": bool(r["ok"]),
                     "result": (r["result"] or "")[:100],
                     "trigger_source": r["trigger_source"] or ""}
                    for r in runs]
            except Exception as exc:  # noqa: BLE001
                record_failure("scheduler.health_recent_runs", exc)
            try:
                for status, key in (("parked", "parked"),
                                    ("quarantined", "quarantined")):
                    rows = self.db.query(
                        "SELECT task_id, action, last_error, updated_at "
                        "FROM scheduled_tasks WHERE status = ? "
                        "ORDER BY updated_at DESC LIMIT 10", (status,))
                    out[key] = [
                        {"task_id": r["task_id"], "action": r["action"],
                         "error": r.get("last_error") or "",
                         "since": r["updated_at"]} for r in rows]
                    if out[key]:
                        out["reasons"].append(
                            f"{len(out[key])} task(s) {status}")
                missing = []
                for r in self.db.query(
                        "SELECT DISTINCT action FROM scheduled_tasks "
                        "WHERE status IN ('pending','snoozed','parked')"):
                    if r["action"] not in self._action_handlers:
                        missing.append(r["action"])
                out["missing_handlers"] = sorted(missing)
                if missing and not out["parked"]:
                    out["reasons"].append(
                        "no handler registered for: "
                        + ", ".join(sorted(missing)[:5]))
                if getattr(self, "_tick_query_failures", 0):
                    out["reasons"].append(
                        f"tick query failing "
                        f"({self._tick_query_failures} consecutive)")
            except Exception as exc:  # noqa: BLE001
                record_failure("scheduler.health_parked", exc)
            out["ok"] = not out["reasons"]
        except Exception as exc:  # noqa: BLE001 - health never raises
            out["ok"] = False
            out["reasons"].append(f"health check errored: {exc}")
        return out

    def _worker_loop(self, generation: int | None = None,
                     catch_up: bool = False) -> None:
        """Background worker loop (generation-guarded)."""
        if generation is None:
            generation = getattr(self, "_generation", 0)
        if catch_up and generation == getattr(self, "_generation", 0):
            try:
                fired = self.catch_up_on_startup()
                if fired:
                    _log.info("scheduler caught up %d missed task(s)",
                              len(fired))
            except Exception:  # noqa: BLE001
                _log.exception("scheduler catch-up failed")
        while self._running and not getattr(self, "_stopping", False) \
                and generation == getattr(self, "_generation", 0):
            try:
                self._tick_started_at = time.time()
                # Non-blocking: firings settle on the lanes while the
                # loop keeps ticking — a hung job wedges only its
                # own lane, never the loop or later due jobs.
                self._tick(wait=False)
            except Exception as exc:  # noqa: BLE001 - loop must not die
                self._tick_errors = getattr(self, '_tick_errors', 0) + 1
                record_failure("scheduler.tick", exc)
                _log.exception("Scheduler tick failed")
            finally:
                # A completed tick clears the stall state; a wedged
                # tick never reaches here, which is exactly what the
                # watchdog detects.
                self._tick_started_at = None
                self._tick_job = None
                self._tick_stall_reported_at = None
            time.sleep(1)  # Check every second

    # ── tick-stall watchdog (hang-fix 2026-12-13) ────────────────────
    def _start_tick_watchdog(self) -> None:
        """Start the tick-stall watchdog thread. Idempotent; a
        non-positive stall threshold disables it entirely."""
        if float(getattr(self, "_tick_stall_s", 0) or 0) <= 0:
            return
        if (self._tick_watchdog_thread is not None
                and self._tick_watchdog_thread.is_alive()):
            return
        self._tick_watchdog_stop.clear()
        thread = threading.Thread(
            target=self._tick_watchdog_loop, daemon=True,
            name="user-scheduler-watchdog")
        self._tick_watchdog_thread = thread
        thread.start()

    def _stop_tick_watchdog(self) -> None:
        """Stop the tick-stall watchdog (bounded join)."""
        self._tick_watchdog_stop.set()
        thread = self._tick_watchdog_thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=5.0)

    def _tick_watchdog_loop(self) -> None:
        """Sweep every 30 s; a failed sweep never kills the watch."""
        while not self._tick_watchdog_stop.is_set():
            try:
                self._tick_watchdog_once()
            except Exception as exc:  # noqa: BLE001 - the watch must not die
                _log.debug("scheduler tick watchdog sweep failed: %s", exc)
            self._tick_watchdog_stop.wait(30.0)

    def _tick_watchdog_once(self) -> None:
        """One sweep: journal a tick stalled past the threshold.

        Detection only — no job is killed (see the no-cap doctrine
        in ``_job_timeout_s``). The stuck worker thread's stack is
        captured so the log says which job wedged the tick and
        where; one report per episode, re-armed when a tick
        completes.
        """
        started_at = getattr(self, "_tick_started_at", None)
        if started_at is None:
            return
        stall_s = float(getattr(self, "_tick_stall_s", 0) or 0)
        if stall_s <= 0:
            return
        age = time.time() - float(started_at)
        if age <= stall_s:
            return
        reported_at = getattr(self, "_tick_stall_reported_at", None)
        if reported_at is not None and time.time() - float(reported_at) < stall_s:
            return
        self._tick_stall_reported_at = time.time()
        job = getattr(self, "_tick_job", None) or "?"
        stack = ""
        worker = getattr(self, "_worker_thread", None)
        if worker is not None:
            try:
                frame = sys._current_frames().get(worker.ident or 0)
                if frame is not None:
                    stack = "".join(
                        traceback.format_stack(frame))[-4000:]
            except Exception:  # noqa: BLE001 - stack capture is best-effort
                stack = ""
        detail = (f"scheduler tick stalled for {age:.0f}s "
                  f"(threshold {stall_s:.0f}s) on job {job}")
        _log.warning("scheduler tick watchdog: %s", detail)
        if stack:
            _log.warning("scheduler tick watchdog: stuck stack:\n%s", stack)
        try:
            record_failure("scheduler.tick_stall",
                           RuntimeError(detail + ("\n" + stack if stack else "")))
        except Exception:  # noqa: BLE001 - journaling never breaks the watch
            pass

    def _tick(self, *, wait: bool = True) -> None:
        """Process due tasks — in parallel on the firing lanes.

        When a resource advisor is injected and reports pressure, heavy
        tasks are deferred this tick (they stay pending and are retried on
        the next tick); light tasks still run.  Every firing goes through
        its missed-fire / overlap / timeout / retry / dead-letter policy;
        every execution lands one row in ``task_runs``.  Due rows page
        in bounded batches (see :meth:`_due_batches`) — memory is
        bounded, work is not.

        Wave 3: firings no longer run inline-serially.  Reminders ride
        the INTERACTIVE lane, cron/one-time the STANDARD lane, each
        task keyed to its own FIFO; a hung job wedges only its lane.
        ``wait=True`` (direct/manual tick) settles the batch before
        returning, as before; the worker loop passes ``wait=False``
        and keeps ticking every second while firings settle in the
        background — rows already dispatched are skipped, never
        re-fired, so a hung job cannot stall later ticks either.
        """
        from ..core.lanes import INTERACTIVE, STANDARD
        now = time.time()
        self._last_tick_at = now
        defer_heavy, pressure_reasons = self._pressure_gate()
        deferred = 0
        # Overlap-record memory: a skip recorded over a day ago for a
        # firing that never completed is stale bookkeeping, not a
        # live gate — prune it so the set cannot grow for the life
        # of the process (a still-overlapping task re-records once).
        if getattr(self, "_overlap_recorded", None):
            self._overlap_recorded = {
                key for key in self._overlap_recorded
                if key[1] >= now - 86400.0}
        for kind, fire, label in (
                ("cron", self._fire_cron, "tick_cron"),
                ("reminder", self._fire_reminder, "tick_reminder"),
                ("one_time", self._fire_task, "tick_task")):
            priority = INTERACTIVE if kind == "reminder" else STANDARD
            for rows in self._due_batches(
                    kind, now, failure_label=f"scheduler.{label}_rows",
                    tick=True):
                items = []
                for row in rows:
                    if self._already_dispatched(row["task_id"]):
                        continue
                    if self._maybe_defer(row, defer_heavy,
                                         pressure_reasons):
                        deferred += 1
                        continue
                    # Firing clears the deferral streak: the count
                    # is consecutive deferrals, not a lifetime tally
                    # that grows a dict entry per task forever.
                    self._deferrals.pop(row["task_id"], None)
                    items.append({
                        "kind": kind, "fire": fire, "row": dict(row),
                        "now": now, "label": label,
                        "priority": priority})
                self._dispatch_firings(items, wait=wait)
        if deferred:
            _log.info(
                "Scheduler tick deferred %d heavy task(s) under resource pressure "
                "[%s]; they remain pending and will be retried next tick",
                deferred,
                "; ".join(pressure_reasons) if pressure_reasons else "no reasons reported",
            )
            self._emit("deferred", {"count": deferred,
                                    "reasons": pressure_reasons})
        # H-25: run health() + self_heal() on stuck missions each tick.
        runner = getattr(self, "mission_runner", None)
        if runner is not None:
            try:
                _health = runner.health()
                for _mid in (_health or {}).get("stuck") or []:
                    runner.self_heal(_mid, background=True)
            except Exception as exc:  # noqa: BLE001 - watchdog never breaks the tick
                record_failure("scheduler.mission_watchdog", exc)

    # ── firing (missed-fire / overlap / timeout / retry / dead-letter) ──

    def _overlap_decision(self, task_id: str,
                          meta: dict[str, Any]) -> str:
        """'run' | 'skip' | 'queue' based on in-flight state + policy."""
        with self._flight_lock:
            in_flight = task_id in self._in_flight
        if not in_flight:
            return "run"
        policy = str(meta.get("overlap_policy") or "skip").strip().lower()
        if policy not in OVERLAP_POLICIES:
            policy = "skip"
        return "run" if policy == "concurrent" else policy

    def _mark_flight(self, task_id: str, on: bool) -> None:
        with self._flight_lock:
            if on:
                self._in_flight.add(task_id)
            else:
                self._in_flight.discard(task_id)

    @staticmethod
    def _retry_delay(base_s: float, fail_count: int) -> float:
        """Exponential backoff with a touch of jitter: base * 2^(n-1)."""
        delay = max(5.0, float(base_s or 60.0)) * (2.0 ** max(0, fail_count - 1))
        delay = min(delay, 24 * 3600.0)
        return delay * (0.75 + random.random() * 0.5)

    @staticmethod
    def _job_timeout_s(meta: dict[str, Any]) -> float:
        """The job's explicit timeout bound; 0 = no cap (the default).

        Doctrine: no job is abandoned merely for running past a fixed
        timeout — jobs run and finish.  Only an owner-set
        ``timeout_s`` in metadata bounds a run, and expiry records
        ABANDONED, never FAILED.
        """
        try:
            return max(0.0, float(meta.get("timeout_s") or 0.0))
        except (TypeError, ValueError):
            return 0.0

    async def _run_guarded(self, action: str, parameters: dict[str, Any],
                           timeout_s: float) -> Any:
        """Run an action handler with an optional explicit bound.

        Raises MissingHandlerError when no handler is registered (a
        broken task, not a quiet no-op — it parks), and
        JobAbandonedError when an explicit ``timeout_s`` bound
        expires (abandoned, never failed).
        """
        handler = self._action_handlers.get(action)
        if handler is None:
            raise MissingHandlerError(
                f"no handler registered for action {action!r}")
        if asyncio.iscoroutinefunction(handler):
            coro = handler(**parameters)
            if timeout_s and timeout_s > 0:
                try:
                    outcome = await asyncio.wait_for(coro, timeout_s)
                except TimeoutError:
                    raise JobAbandonedError(
                        f"action {action!r} abandoned at its explicit "
                        f"{timeout_s:g}s bound")
            else:
                outcome = await coro
        elif timeout_s and timeout_s > 0:
            # Sync handler with an explicit bound: run it on a
            # thread so the bound is real. On expiry the thread is
            # abandoned (labeled, never killed mid-write) and the
            # firing records ABANDONED — the old code silently
            # ignored timeout_s for sync handlers.
            # Dedicated executor: the default executor is joined by
            # asyncio.run's shutdown, which would re-impose the
            # handler's full duration on the caller.
            import concurrent.futures as _cf
            pool = _cf.ThreadPoolExecutor(
                max_workers=1, thread_name_prefix="nm-legacy-abandoned")
            try:
                outcome = await asyncio.wait_for(
                    asyncio.wrap_future(
                        pool.submit(handler, **parameters)),
                    timeout_s)
            except TimeoutError:
                pool.shutdown(wait=False)
                raise JobAbandonedError(
                    f"action {action!r} abandoned at its explicit "
                    f"{timeout_s:g}s bound (sync handler thread "
                    "left to finish on its own)")
            pool.shutdown(wait=False)
        else:
            outcome = handler(**parameters)
        # Declared failure is failure: a handler returning False /
        # {"ok": False} must not journal as a successful run.
        if outcome is False or (isinstance(outcome, dict)
                                and outcome.get("ok") is False):
            raise RuntimeError(
                f"action {action!r} reported failure: "
                f"{str(outcome)[:200]}")
        return outcome

    async def _fire_cron(self, row: dict[str, Any], now: float) -> bool:
        """Fire one due cron/rrule job through its full policy chain.

        Returns True when the action actually executed."""
        task_id = row["task_id"]
        meta = self._row_metadata(row)
        action = row["action"]
        parameters = self._params(row)  # CorruptTaskError -> quarantine
        # Doctrine: no default wall-clock cap — jobs run and finish.
        # Only an explicit timeout_s in metadata bounds the run, and
        # expiry is ABANDONED, never FAILED.
        timeout_s = self._job_timeout_s(meta)

        decision = self._overlap_decision(task_id, meta)
        if decision == "skip":
            self._advance_cron(row, meta, now)
            self._record_run(task_id, now, 0.0, False,
                             "skipped: previous run still in flight "
                             "(overlap_policy=skip)", "tick",
                             status="skipped")
            _log.info("cron %s skipped (overlap)", task_id)
            return False
        if decision == "queue":
            return False  # leave it for the next tick

        # missed-fire policy
        lateness = now - float(row.get("next_run") or now)
        stale_after = float(meta.get("stale_after_s") or 24 * 3600)
        if lateness > stale_after:
            self._advance_cron(row, meta, now)
            self._record_run(task_id, now, 0.0, False,
                             f"missed: firing {int(lateness)}s stale "
                             f"(>{int(stale_after)}s)", "tick",
                             status="missed")
            self._emit("missed", {"task_id": task_id, "action": action,
                                  "lateness_s": int(lateness)})
            _log.warning("cron %s missed (stale %ds) — advanced",
                         task_id, int(lateness))
            return False
        if lateness > self._grace(meta) and \
                meta.get("missed_fire_policy") == "skip":
            self._advance_cron(row, meta, now)
            self._record_run(task_id, now, 0.0, False,
                             f"skipped: missed by {int(lateness)}s "
                             "(missed_fire_policy=skip)", "tick",
                             status="skipped")
            self._emit("missed", {"task_id": task_id, "action": action,
                                  "lateness_s": int(lateness)})
            return False
        # fire_now (default): coalesce — one run now, however late.
        if action not in self._action_handlers:
            self._park(task_id, action)
            return False
        concurrent = str(meta.get("overlap_policy") or "skip") == "concurrent"
        token = self._claim(task_id, ("pending",), concurrent=concurrent)
        if token is None:
            return False  # another instance owns this firing
        started = time.time()
        self._mark_flight(task_id, True)
        try:
            try:
                await self._run_guarded(action, parameters, timeout_s)
            except MissingHandlerError:
                self._mark_flight(task_id, False)
                self._release_claim(task_id, token)
                token = None
                self._park(task_id, action)
                return False
            except JobAbandonedError as exc:
                seconds = time.time() - started
                self._mark_flight(task_id, False)
                self._cron_abandoned(row, meta, now, seconds, str(exc))
                return True
            except Exception as exc:  # noqa: BLE001
                seconds = time.time() - started
                self._mark_flight(task_id, False)
                self._cron_failed(row, meta, now, seconds, str(exc))
                return True
            seconds = time.time() - started
            self._mark_flight(task_id, False)
            # success resets the failure streak
            if self._fail_count(row, meta):
                self._write_meta(task_id, {"fail_count": 0})
            run_count = int(row.get("run_count") or 0) + 1
            next_run = self._advance_cron(row, meta, now, counted=True)
            self._record_run(task_id, started, seconds, True,
                             f"run {run_count}", "tick")
            self._emit("fired", {"task_id": task_id, "action": action,
                                 "seconds": round(seconds, 2),
                                 "run_count": run_count})
            _log.info(f"Executed cron job: {task_id} (run {run_count})")
            if row.get("max_runs") and run_count >= int(row["max_runs"]):
                with self.db.transaction():
                    self.db.execute(
                        "UPDATE scheduled_tasks SET status = 'completed', "
                        "updated_at = ? WHERE task_id = ?",
                        (time.time(), task_id))
            return True
        finally:
            self._mark_flight(task_id, False)
            self._release_claim(task_id, token)

    def _advance_cron(self, row: dict[str, Any], meta: dict[str, Any],
                      now: float, *, counted: bool = False) -> float | None:
        """Move a cron/rrule job to its next firing.  Returns next_run.

        ``run_count``/``last_run`` move only when ``counted`` (an
        actual execution) — skips and misses advance the schedule
        without pretending the job ran.
        """
        task_id = row["task_id"]
        nxt = self._next_valid(row, meta, now)
        with self.db.transaction():
            if nxt is None:
                # exhausted RRULE (COUNT/UNTIL) — retire like a one-shot
                self.db.execute(
                    "UPDATE scheduled_tasks SET status = 'completed', "
                    "updated_at = ? WHERE task_id = ?",
                    (time.time(), task_id))
                if counted:
                    self.db.execute(
                        "UPDATE cron_jobs SET last_run = ?, "
                        "run_count = run_count + 1 WHERE task_id = ?",
                        (now, task_id))
            elif counted:
                self.db.execute(
                    "UPDATE cron_jobs SET last_run = ?, next_run = ?, "
                    "run_count = run_count + 1 WHERE task_id = ?",
                    (now, nxt, task_id))
            else:
                self.db.execute(
                    "UPDATE cron_jobs SET next_run = ? WHERE task_id = ?",
                    (nxt, task_id))
        return nxt

    def _cron_abandoned(self, row: dict[str, Any], meta: dict[str, Any],
                        now: float, seconds: float, error: str) -> None:
        """Abandoned path: schedule advances, failure streak untouched.

        The system gave up at the job's explicit bound — the job did
        not fail, so no fail_count increment, no retry burn, no
        dead-letter, no pause_on_failure.  The next firing lands on
        the schedule's own clock.
        """
        task_id = row["task_id"]
        self._record_run(task_id, now - seconds, seconds, False,
                         f"abandoned: {error[:300]}", "tick",
                         status="abandoned")
        self._advance_cron(row, meta, now, counted=True)
        self._emit("abandoned", {"task_id": task_id,
                                 "action": row["action"],
                                 "error": error[:300]})
        _log.warning("cron %s abandoned at explicit bound: %s",
                     task_id, error[:200])

    def _cron_failed(self, row: dict[str, Any], meta: dict[str, Any],
                     now: float, seconds: float, error: str) -> None:
        """Failure path: backoff + retry, or dead-letter at max_attempts.

        The schedule ALWAYS advances — a failing job never hot-loops the
        tick.  Retries wait out an exponential backoff; after
        ``max_attempts`` the task is dead-lettered (status 'dead') for a
        human to inspect instead of spamming the log every second.
        """
        task_id = row["task_id"]
        fail_count = self._fail_count(row, meta) + 1
        max_attempts = max(1, int(meta.get("max_attempts") or 1))
        self._record_run(task_id, now - seconds, seconds, False,
                         f"failed (attempt {fail_count}): {error[:300]}",
                         "tick")
        try:
            with self.db.transaction():
                self.db.execute(
                    "UPDATE cron_jobs SET last_run = ?, "
                    "run_count = run_count + 1 WHERE task_id = ?",
                    (now, task_id))
                self.db.execute(
                    "UPDATE scheduled_tasks SET last_error = ? "
                    "WHERE task_id = ?", (error[:500], task_id))
        except Exception as exc:  # noqa: BLE001
            record_failure("scheduler.cron_failed_count", exc)
        if meta.get("pause_on_failure"):
            # Temporal --pause-on-failure gold: stop the schedule on the
            # first failure so a human can inspect; resume() restarts it.
            with self.db.transaction():
                self.db.execute(
                    "UPDATE scheduled_tasks SET status = 'paused', "
                    "updated_at = ? WHERE task_id = ?",
                    (time.time(), task_id))
            self._persist_fail_count(task_id, fail_count)
            self._write_meta(task_id, {"paused_at": time.time()})
            self._emit("failed", {"task_id": task_id, "action": row["action"],
                                  "fail_count": fail_count,
                                  "paused": True,
                                  "error": error[:300]})
            _log.warning("cron %s paused after failure (pause_on_failure): %s",
                         task_id, error[:200])
            return
        if fail_count >= max_attempts:
            with self.db.transaction():
                self.db.execute(
                    "UPDATE scheduled_tasks SET status = 'dead', updated_at = ? "
                    "WHERE task_id = ?", (time.time(), task_id))
            self._persist_fail_count(task_id, fail_count)
            self._emit("dead", {"task_id": task_id, "action": row["action"],
                                "fail_count": fail_count, "error": error[:300]})
            _log.error("cron %s dead-lettered after %d failures: %s",
                       task_id, fail_count, error[:200])
            return
        delay = self._retry_delay(float(meta.get("retry_base_s") or 60.0),
                                  fail_count)
        retry_at = now + delay
        with self.db.transaction():
            self.db.execute(
                "UPDATE cron_jobs SET next_run = ? WHERE task_id = ?",
                (retry_at, task_id))
        self._persist_fail_count(task_id, fail_count)
        self._emit("failed", {"task_id": task_id, "action": row["action"],
                              "fail_count": fail_count,
                              "max_attempts": max_attempts,
                              "retry_in_s": int(delay), "error": error[:300]})
        _log.warning("cron %s failed (attempt %d/%d) — retry in %ds: %s",
                     task_id, fail_count, max_attempts, int(delay),
                     error[:200])

    async def _fire_reminder(self, row: dict[str, Any], now: float) -> bool:
        """Fire one due reminder through its policy chain.

        Returns True when the action actually executed."""
        task_id = row["task_id"]
        meta = self._row_metadata(row)
        action = row["action"]
        parameters = self._params(row)
        timeout_s = self._job_timeout_s(meta)

        decision = self._overlap_decision(task_id, meta)
        if decision == "skip":
            key = (task_id, float(row.get("due_at") or 0.0))
            if key not in self._overlap_recorded:
                self._overlap_recorded.add(key)
                self._record_run(task_id, now, 0.0, False,
                                 "skipped: previous run still in flight "
                                 "(overlap_policy=skip)", "tick",
                                 status="skipped")
            return False
        if decision == "queue":
            return False

        # quiet hours: shift the firing to the window end (DND), don't drop it
        quiet = meta.get("quiet_hours") or []
        shifted = _quiet_shift(
            now, tuple(quiet) if len(quiet) == 2 else None,
            meta.get("tz") or None)
        if shifted is not None:
            with self.db.transaction():
                self.db.execute(
                    "UPDATE reminders SET due_at = ? WHERE task_id = ?",
                    (shifted, task_id))
                self.db.execute(
                    "UPDATE scheduled_tasks SET status = 'pending', "
                    "updated_at = ? WHERE task_id = ?",
                    (time.time(), task_id))
            self._record_run(
                task_id, now, 0.0, False,
                f"suppressed: quiet hours → shifted to "
                f"{_fmt_next(shifted, meta.get('tz') or None)}", "tick",
                status="suppressed")
            self._emit("deferred", {"task_id": task_id, "action": action,
                                    "reason": "quiet_hours",
                                    "shifted_to": shifted})
            _log.info("reminder %s in quiet hours — shifted to %s",
                      task_id, _fmt_next(shifted, meta.get("tz") or None))
            return False

        due_at = float(row.get("due_at") or now)
        lateness = now - due_at
        stale_after = float(meta.get("stale_after_s") or 6 * 3600)
        if lateness > stale_after or (
                lateness > self._grace(meta)
                and meta.get("missed_fire_policy") == "skip"):
            with self.db.transaction():
                self.db.execute(
                    "UPDATE scheduled_tasks SET status = 'missed', "
                    "updated_at = ? WHERE task_id = ?",
                    (time.time(), task_id))
            self._record_run(task_id, now, 0.0, False,
                             f"missed: reminder {int(lateness)}s overdue",
                             "tick", status="missed")
            self._emit("missed", {"task_id": task_id, "action": action,
                                  "lateness_s": int(lateness)})
            _log.warning("reminder %s missed (%ds overdue)", task_id,
                         int(lateness))
            return False

        if action not in self._action_handlers:
            self._park(task_id, action)
            return False
        concurrent = str(meta.get("overlap_policy") or "skip") == "concurrent"
        token = self._claim(task_id, ("pending", "snoozed"),
                            concurrent=concurrent)
        if token is None:
            return False
        self._overlap_recorded.discard((task_id, due_at))
        started = time.time()
        self._mark_flight(task_id, True)
        try:
            try:
                await self._run_guarded(action, parameters, timeout_s)
            except MissingHandlerError:
                self._mark_flight(task_id, False)
                self._release_claim(task_id, token)
                token = None
                self._park(task_id, action)
                return False
            except JobAbandonedError as exc:
                seconds = time.time() - started
                self._mark_flight(task_id, False)
                self._reminder_abandoned(row, meta, now, seconds, str(exc))
                return True
            except Exception as exc:  # noqa: BLE001
                seconds = time.time() - started
                self._mark_flight(task_id, False)
                self._reminder_failed(row, meta, now, seconds, str(exc),
                                      due_at)
                return True
            seconds = time.time() - started
            self._mark_flight(task_id, False)
            if self._fail_count(row, meta):
                self._write_meta(task_id, {"fail_count": 0})
            # nag mode (Due-app "auto snooze"): re-fire until acknowledged
            nag_every = float(meta.get("nag_every_s") or 0.0)
            max_nags = int(meta.get("max_nags") or 0)
            nag_count = int(meta.get("nag_count") or 0)
            if nag_every > 0 and nag_count < max_nags:
                nag_count += 1
                next_due = time.time() + nag_every
                with self.db.transaction():
                    self.db.execute(
                        "UPDATE reminders SET due_at = ? WHERE task_id = ?",
                        (next_due, task_id))
                    self.db.execute(
                        "UPDATE scheduled_tasks SET status = 'pending', "
                        "updated_at = ? WHERE task_id = ?",
                        (time.time(), task_id))
                self._write_meta(task_id, {"nag_count": nag_count})
                self._record_run(task_id, started, seconds, True,
                                 f"fired (nag {nag_count}/{max_nags})", "tick")
                self._emit("fired", {"task_id": task_id, "action": action,
                                     "seconds": round(seconds, 2),
                                     "lateness_s": int(lateness),
                                     "nag": nag_count, "max_nags": max_nags})
                _log.info("reminder %s fired (nag %d/%d)", task_id,
                          nag_count, max_nags)
                return True
            await self.complete_reminder(task_id)
            note = (f"fired {int(lateness)}s late"
                    if lateness > 1 else "fired on time")
            self._record_run(task_id, started, seconds, True, note, "tick")
            self._emit("fired", {"task_id": task_id, "action": action,
                                 "seconds": round(seconds, 2),
                                 "lateness_s": int(lateness)})
            _log.info(f"Executed reminder: {task_id}")
            return True
        finally:
            self._mark_flight(task_id, False)
            self._release_claim(task_id, token)

    def _reminder_abandoned(self, row: dict[str, Any],
                            meta: dict[str, Any], now: float,
                            seconds: float, error: str) -> None:
        """Abandoned reminder: stays pending, refires after a delay.

        Not completed, not failed, not dead — the system gave up at
        the explicit bound, so the reminder is owed another firing.
        """
        task_id = row["task_id"]
        delay = self._retry_delay(float(meta.get("retry_base_s") or 60.0), 1)
        self._record_run(task_id, now - seconds, seconds, False,
                         f"abandoned: {error[:300]}", "tick",
                         status="abandoned")
        with self.db.transaction():
            self.db.execute(
                "UPDATE reminders SET due_at = ? WHERE task_id = ?",
                (now + delay, task_id))
            self.db.execute(
                "UPDATE scheduled_tasks SET status = 'pending', "
                "updated_at = ? WHERE task_id = ?",
                (time.time(), task_id))
        self._emit("abandoned", {"task_id": task_id,
                                 "action": row["action"],
                                 "retry_in_s": int(delay),
                                 "error": error[:300]})
        _log.warning("reminder %s abandoned at explicit bound — "
                     "refire in %ds", task_id, int(delay))

    def _reminder_failed(self, row: dict[str, Any], meta: dict[str, Any],
                         now: float, seconds: float, error: str,
                         due_at: float) -> None:
        task_id = row["task_id"]
        fail_count = self._fail_count(row, meta) + 1
        max_attempts = max(1, int(meta.get("max_attempts") or 1))
        self._record_run(task_id, now - seconds, seconds, False,
                         f"failed (attempt {fail_count}): {error[:300]}",
                         "tick")
        if meta.get("pause_on_failure"):
            with self.db.transaction():
                self.db.execute(
                    "UPDATE scheduled_tasks SET status = 'paused', "
                    "paused_at = ?, last_error = ?, updated_at = ? "
                    "WHERE task_id = ?",
                    (time.time(), error[:500], time.time(), task_id))
            self._persist_fail_count(task_id, fail_count)
            self._write_meta(task_id, {"paused_at": time.time()})
            self._emit("failed", {"task_id": task_id,
                                  "action": row["action"],
                                  "fail_count": fail_count,
                                  "paused": True, "error": error[:300]})
            return
        if fail_count >= max_attempts:
            with self.db.transaction():
                self.db.execute(
                    "UPDATE scheduled_tasks SET status = 'dead', updated_at = ? "
                    "WHERE task_id = ?", (time.time(), task_id))
            self._persist_fail_count(task_id, fail_count)
            self._emit("dead", {"task_id": task_id, "action": row["action"],
                                "fail_count": fail_count, "error": error[:300]})
            _log.error("reminder %s dead-lettered after %d failures: %s",
                       task_id, fail_count, error[:200])
            return
        delay = self._retry_delay(float(meta.get("retry_base_s") or 60.0),
                                  fail_count)
        with self.db.transaction():
            self.db.execute(
                "UPDATE reminders SET due_at = ? WHERE task_id = ?",
                (now + delay, task_id))
            self.db.execute(
                "UPDATE scheduled_tasks SET status = 'pending', updated_at = ? "
                "WHERE task_id = ?", (time.time(), task_id))
        self._persist_fail_count(task_id, fail_count)
        self._emit("failed", {"task_id": task_id, "action": row["action"],
                              "fail_count": fail_count,
                              "max_attempts": max_attempts,
                              "retry_in_s": int(delay), "error": error[:300]})
        _log.warning("reminder %s failed (attempt %d/%d) — retry in %ds: %s",
                     task_id, fail_count, max_attempts, int(delay),
                     error[:200])

    async def _fire_task(self, row: dict[str, Any], now: float) -> bool:
        """Fire one due one-time task through its policy chain.

        Returns True when the action actually executed."""
        task_id = row["task_id"]
        meta = self._row_metadata(row)
        action = row["action"]
        parameters = self._params(row)
        timeout_s = self._job_timeout_s(meta)
        run_at = float(meta.get("run_at") or now)

        decision = self._overlap_decision(task_id, meta)
        if decision != "run":
            if decision == "skip":
                key = (task_id, run_at)
                if key not in self._overlap_recorded:
                    self._overlap_recorded.add(key)
                    self._record_run(task_id, now, 0.0, False,
                                     "skipped: previous run still in flight "
                                     "(overlap_policy=skip)", "tick",
                                     status="skipped")
            return False

        # quiet hours: shift the firing to the window end (DND), don't drop it
        quiet = meta.get("quiet_hours") or []
        shifted = _quiet_shift(
            now, tuple(quiet) if len(quiet) == 2 else None,
            meta.get("tz") or None)
        if shifted is not None:
            self._write_meta(task_id, {"run_at": shifted})
            self._record_run(
                task_id, now, 0.0, False,
                f"suppressed: quiet hours → shifted to "
                f"{_fmt_next(shifted, meta.get('tz') or None)}", "tick",
                status="suppressed")
            self._emit("deferred", {"task_id": task_id, "action": action,
                                    "reason": "quiet_hours",
                                    "shifted_to": shifted})
            _log.info("one-time task %s in quiet hours — shifted to %s",
                      task_id, _fmt_next(shifted, meta.get("tz") or None))
            return False

        lateness = now - run_at
        stale_after = float(meta.get("stale_after_s") or 3600)
        if lateness > stale_after or (
                lateness > self._grace(meta)
                and meta.get("missed_fire_policy") == "skip"):
            with self.db.transaction():
                self.db.execute(
                    "UPDATE scheduled_tasks SET status = 'missed', "
                    "updated_at = ? WHERE task_id = ?",
                    (time.time(), task_id))
            self._record_run(task_id, now, 0.0, False,
                             f"missed: one-time task {int(lateness)}s overdue",
                             "tick", status="missed")
            self._emit("missed", {"task_id": task_id, "action": action,
                                  "lateness_s": int(lateness)})
            return False

        if action not in self._action_handlers:
            self._park(task_id, action)
            return False
        concurrent = str(meta.get("overlap_policy") or "skip") == "concurrent"
        token = self._claim(task_id, ("pending",), concurrent=concurrent)
        if token is None:
            return False
        self._overlap_recorded.discard((task_id, run_at))
        started = time.time()
        self._mark_flight(task_id, True)
        try:
            await self._run_guarded(action, parameters, timeout_s)
        except MissingHandlerError:
            self._mark_flight(task_id, False)
            self._release_claim(task_id, token)
            self._park(task_id, action)
            return False
        except JobAbandonedError as exc:
            seconds = time.time() - started
            self._mark_flight(task_id, False)
            delay = self._retry_delay(
                float(meta.get("retry_base_s") or 60.0), 1)
            self._record_run(task_id, started, seconds, False,
                             f"abandoned: {str(exc)[:300]}", "tick",
                             status="abandoned")
            self._write_meta(task_id, {"run_at": now + delay})
            self._emit("abandoned", {"task_id": task_id, "action": action,
                                     "retry_in_s": int(delay),
                                     "error": str(exc)[:300]})
            _log.warning("one-time task %s abandoned at explicit bound "
                         "— refire in %ds", task_id, int(delay))
            self._release_claim(task_id, token)
            return True
        except Exception as exc:  # noqa: BLE001
            seconds = time.time() - started
            self._mark_flight(task_id, False)
            fail_count = self._fail_count(row, meta) + 1
            max_attempts = max(1, int(meta.get("max_attempts") or 1))
            self._record_run(task_id, started, seconds, False,
                             f"failed (attempt {fail_count}): {str(exc)[:300]}",
                             "tick")
            if meta.get("pause_on_failure"):
                with self.db.transaction():
                    self.db.execute(
                        "UPDATE scheduled_tasks SET status = 'paused', "
                        "paused_at = ?, last_error = ?, updated_at = ? "
                        "WHERE task_id = ?",
                        (time.time(), str(exc)[:500], time.time(), task_id))
                self._persist_fail_count(task_id, fail_count)
                self._write_meta(task_id, {"paused_at": time.time()})
                self._emit("failed", {"task_id": task_id, "action": action,
                                      "fail_count": fail_count,
                                      "paused": True,
                                      "error": str(exc)[:300]})
                self._release_claim(task_id, token)
                return True
            if fail_count >= max_attempts:
                with self.db.transaction():
                    self.db.execute(
                        "UPDATE scheduled_tasks SET status = 'dead', "
                        "updated_at = ? WHERE task_id = ?",
                        (time.time(), task_id))
                self._persist_fail_count(task_id, fail_count)
                self._emit("dead", {"task_id": task_id, "action": action,
                                    "fail_count": fail_count,
                                    "error": str(exc)[:300]})
                _log.error("one-time task %s dead-lettered after %d failures",
                           task_id, fail_count)
                self._release_claim(task_id, token)
                return True
            delay = self._retry_delay(float(meta.get("retry_base_s") or 60.0),
                                      fail_count)
            self._write_meta(task_id, {"fail_count": fail_count,
                                       "run_at": now + delay})
            self._emit("failed", {"task_id": task_id, "action": action,
                                  "fail_count": fail_count,
                                  "max_attempts": max_attempts,
                                  "retry_in_s": int(delay),
                                  "error": str(exc)[:300]})
            _log.warning("one-time task %s failed (attempt %d/%d) — "
                         "retry in %ds", task_id, fail_count, max_attempts,
                         int(delay))
            self._release_claim(task_id, token)
            return True
        seconds = time.time() - started
        self._mark_flight(task_id, False)
        with self.db.transaction():
            self.db.execute(
                "UPDATE scheduled_tasks SET status = 'completed', "
                "updated_at = ? WHERE task_id = ?", (time.time(), task_id))
        self._record_run(task_id, started, seconds, True, "completed", "tick")
        self._emit("fired", {"task_id": task_id, "action": action,
                             "seconds": round(seconds, 2)})
        _log.info(f"Executed one-time task: {task_id}")
        self._release_claim(task_id, token)
        return True

    async def _execute_action(self, action: str,
                              parameters: dict[str, Any]) -> None:
        """Execute an action (legacy entry point — no timeout).

        Prefer :meth:`_run_guarded`.  Kept because event-hook triggering
        and external callers use it.
        """
        await self._run_guarded(action, parameters, 0.0)

    # ── Resource-aware gating ──────────────────────────────────────────────

    def _pressure_gate(self) -> tuple[bool, list[str]]:
        """Consult the injected resource advisor once per tick.

        Returns ``(defer_heavy, reasons)``.  Heavy tasks are deferred when
        the advisory reports ``throttled`` or ``ok == False``.  Never
        raises and never blocks: with no advisor injected there is no
        gating, and a failing advisor fails closed for heavy work while
        light tasks still run.
        """
        advisor = self._resources
        if advisor is None:
            return False, []
        try:
            advisory = advisor.consult()
        except Exception as exc:  # noqa: BLE001 - advisor must never break the tick
            _log.warning(
                "Resource consult failed (%s); deferring heavy tasks this tick", exc
            )
            return True, [f"consult failed: {exc}"]
        if not isinstance(advisory, dict):
            _log.warning(
                "Resource consult returned %s; deferring heavy tasks this tick",
                type(advisory).__name__,
            )
            return True, ["consult returned non-dict advisory"]
        throttled = bool(advisory.get("throttled", False))
        ok = bool(advisory.get("ok", True))
        reasons = [str(r) for r in (advisory.get("reasons") or [])]
        if throttled or not ok:
            return True, reasons
        return False, reasons

    def _maybe_defer(
        self,
        row: dict[str, Any],
        defer_heavy: bool,
        pressure_reasons: list[str],
    ) -> bool:
        """Defer a heavy task while pressure is high; log the deferral.

        Returns True when the task was deferred (caller must skip it).
        Deferred tasks are NOT dropped — they stay pending and are picked
        up on a later tick when pressure eases.
        """
        if not defer_heavy:
            return False
        metadata = self._row_metadata(row)
        if not self._is_heavy(metadata):
            return False
        task_id = str(row.get("task_id", "?"))
        task_type = str(row.get("task_type", "task"))
        action = str(row.get("action", "?"))
        self._deferrals[task_id] = self._deferrals.get(task_id, 0) + 1
        _log.warning(
            "Deferring heavy %s task %s (action=%s, deferral #%d): "
            "resource pressure high [%s] — task stays pending, retried next tick",
            task_type,
            task_id,
            action,
            self._deferrals[task_id],
            "; ".join(pressure_reasons) if pressure_reasons else "no reasons reported",
        )
        return True

    # ── claim / park / quarantine / grace helpers ────────────────────

    def _grace(self, meta: dict[str, Any]) -> float:
        value = meta.get("missed_grace_s")
        if value is None:
            return float(getattr(self, "missed_grace_s", 300.0))
        try:
            return max(0.0, float(value))
        except (TypeError, ValueError):
            return float(getattr(self, "missed_grace_s", 300.0))

    @staticmethod
    def _params(row: dict[str, Any]) -> dict[str, Any]:
        raw = row.get("parameters")
        if isinstance(raw, dict):
            return dict(raw)
        try:
            params = json.loads(raw or "{}")
        except (ValueError, TypeError) as exc:
            raise CorruptTaskError(
                f"corrupt parameters JSON: {exc}") from exc
        if not isinstance(params, dict):
            raise CorruptTaskError("parameters JSON is not an object")
        return params

    @staticmethod
    def _fail_count(row: dict[str, Any], meta: dict[str, Any]) -> int:
        return max(int(row.get("fail_count") or 0),
                   int(meta.get("fail_count") or 0))

    def _quarantine(self, task_id: str, error: str,
                    source: str = "tick") -> bool:
        now = time.time()
        try:
            with self.db.transaction():
                cur = self.db.execute(
                    "UPDATE scheduled_tasks SET status = 'quarantined', "
                    "claim_token = '', claimed_at = NULL, last_error = ?, "
                    "updated_at = ? WHERE task_id = ? AND status NOT IN "
                    "('completed','cancelled','quarantined')",
                    (str(error)[:500], now, task_id))
                changed = bool(getattr(cur, "rowcount", 0))
        except Exception as exc:  # noqa: BLE001
            record_failure("scheduler.quarantine", exc)
            return False
        if changed:
            self._write_meta(task_id, {
                "quarantine_error": str(error)[:500],
                "quarantined_at": now})
            self._record_run(task_id, now, 0.0, False,
                             f"quarantined: {str(error)[:300]}", source,
                             status="quarantined")
            self._emit("quarantined", {"task_id": task_id,
                                       "error": str(error)[:300]})
            _log.error("task %s quarantined: %s", task_id, error)
        return changed

    def _park(self, task_id: str, action: str,
              source: str = "tick") -> bool:
        """Park a task whose handler is missing (no retry burn)."""
        now = time.time()
        reason = f"no handler registered for action {action!r}"
        try:
            with self.db.transaction():
                cur = self.db.execute(
                    "UPDATE scheduled_tasks SET status = 'parked', "
                    "claim_token = '', claimed_at = NULL, last_error = ?, "
                    "updated_at = ? WHERE task_id = ? AND status IN "
                    "('pending','snoozed')",
                    (reason, now, task_id))
                changed = bool(getattr(cur, "rowcount", 0))
        except Exception as exc:  # noqa: BLE001
            record_failure("scheduler.park", exc)
            return False
        if changed:
            self._write_meta(task_id, {"parked_reason": reason,
                                       "parked_at": now})
            self._record_run(task_id, now, 0.0, False,
                             f"parked: {reason}", source, status="parked")
            self._emit("parked", {"task_id": task_id, "action": action,
                                  "reason": reason})
            _log.warning("task %s parked: %s", task_id, reason)
        return changed

    def _claim(self, task_id: str, from_statuses: tuple[str, ...], *,
               concurrent: bool = False,
               status_running: bool = True) -> str | None:
        """CAS claim before firing.  Fail-closed: any error -> None.

        Non-concurrent claims move the task to ``running`` so a
        second instance on the same DB cannot double-fire.
        Concurrent claims take the claim token only (status stays
        pending); a token already held by THIS instance does not
        block a concurrent firing, another instance's does.
        """
        token = f"{getattr(self, '_instance_id', 'sched')}:{new_id('claim')}"
        now = time.time()
        stale = float(getattr(self, "claim_stale_after_s", 300.0) or 0.0)
        cutoff = now - stale if stale > 0 else 0.0
        allowed = ", ".join("?" for _ in from_statuses)
        try:
            with self.db.transaction():
                if concurrent or not status_running:
                    cur = self.db.execute(
                        "UPDATE scheduled_tasks SET claim_token = ?, "
                        "claimed_at = ?, updated_at = ? WHERE task_id = ? "
                        f"AND status IN ({allowed}) AND ("
                        "claim_token = '' OR claimed_at IS NULL "
                        "OR claimed_at < ? OR claim_token LIKE ?)",
                        (token, now, now, task_id, *from_statuses, cutoff,
                         f"{getattr(self, '_instance_id', 'sched')}:%"))
                else:
                    cur = self.db.execute(
                        "UPDATE scheduled_tasks SET status = 'running', "
                        "claim_token = ?, claimed_at = ?, updated_at = ? "
                        f"WHERE task_id = ? AND status IN ({allowed}) "
                        "AND (claim_token = '' OR claimed_at IS NULL "
                        "OR claimed_at < ?)",
                        (token, now, now, task_id, *from_statuses, cutoff))
                if not getattr(cur, "rowcount", 0):
                    return None
        except Exception as exc:  # noqa: BLE001 - fail closed
            record_failure("scheduler.claim", exc)
            return None
        self._start_lease_heartbeat(task_id, token)
        return token

    def _start_lease_heartbeat(self, task_id: str, token: str) -> None:
        """Renew a claim lease while its firing runs.

        Without renewal, any job running longer than
        ``claim_stale_after_s`` looks crashed: another instance's
        startup recovery re-arms it and it double-fires. The
        heartbeat CASes ``claimed_at`` forward only while this
        instance still holds the token; release stops it. A dead
        process stops renewing, so stale recovery still works.
        """
        stale = float(getattr(self, "claim_stale_after_s", 300.0) or 0.0)
        if stale <= 0:
            return
        stop = threading.Event()
        if not hasattr(self, "_lease_lock"):
            self._lease_lock = threading.Lock()
            self._lease_stops = {}
        with self._lease_lock:
            self._lease_stops[token] = stop
        interval = max(0.05, stale / 3.0)

        def _beat() -> None:
            while not stop.wait(interval):
                try:
                    with self.db.transaction():
                        cur = self.db.execute(
                            "UPDATE scheduled_tasks SET claimed_at = ? "
                            "WHERE task_id = ? AND claim_token = ?",
                            (time.time(), task_id, token))
                    if not getattr(cur, "rowcount", 0):
                        return  # lease lost; stop renewing
                except Exception as exc:  # noqa: BLE001
                    record_failure("scheduler.lease_heartbeat", exc)
                    return

        threading.Thread(target=_beat, daemon=True,
                         name=f"sched-lease-{task_id}").start()

    def _stop_lease_heartbeat(self, token: str | None) -> None:
        if not token:
            return
        if not hasattr(self, "_lease_lock"):
            return
        with self._lease_lock:
            stop = self._lease_stops.pop(token, None)
        if stop is not None:
            stop.set()

    def _release_claim(self, task_id: str, token: str | None) -> None:
        if not token:
            return
        self._stop_lease_heartbeat(token)
        try:
            with self.db.transaction():
                self.db.execute(
                    "UPDATE scheduled_tasks SET claim_token = '', "
                    "claimed_at = NULL, status = CASE WHEN status = "
                    "'running' THEN 'pending' ELSE status END, "
                    "updated_at = ? WHERE task_id = ? "
                    "AND claim_token = ?",
                    (time.time(), task_id, token))
        except Exception as exc:  # noqa: BLE001
            record_failure("scheduler.release_claim", exc)

    def _recover_stale_running(self) -> list[str]:
        """Mark stale ``running`` claims interrupted and re-arm them;
        the missed-fire policy then applies on the next tick."""
        now = time.time()
        stale = float(getattr(self, "claim_stale_after_s", 300.0) or 0.0)
        cutoff = now - stale if stale > 0 else now
        recovered: list[str] = []
        try:
            rows = self.db.query(
                "SELECT task_id, action, claimed_at, claim_token "
                "FROM scheduled_tasks "
                "WHERE status = 'running' AND (claimed_at IS NULL "
                "OR claimed_at <= ?)", (cutoff,))
        except Exception as exc:  # noqa: BLE001
            record_failure("scheduler.recover_stale", exc)
            return recovered
        for row in rows:
            task_id = row["task_id"]
            try:
                with self.db.transaction():
                    # CAS on the exact claim observed: if the lease
                    # renewed (or a new claim landed) between the
                    # select and here, this recovery must not steal
                    # a live firing.
                    cur = self.db.execute(
                        "UPDATE scheduled_tasks SET status = 'pending', "
                        "claim_token = '', claimed_at = NULL, "
                        "last_error = 'interrupted: stale running claim "
                        "recovered', updated_at = ? WHERE task_id = ? "
                        "AND status = 'running' AND "
                        "COALESCE(claim_token, '') = ? AND "
                        "COALESCE(claimed_at, 0) = ?",
                        (now, task_id,
                         str(row.get("claim_token") or ""),
                         float(row.get("claimed_at") or 0.0)))
                    if not getattr(cur, "rowcount", 0):
                        continue
            except Exception as exc:  # noqa: BLE001
                record_failure("scheduler.recover_stale", exc)
                continue
            self._record_run(task_id, now, 0.0, False,
                             "interrupted: stale running claim recovered",
                             "startup", status="interrupted")
            self._emit("interrupted", {"task_id": task_id,
                                       "action": row.get("action")})
            recovered.append(task_id)
        return recovered

    def _persist_fail_count(self, task_id: str, fail_count: int) -> bool:
        """Persist fail_count; on failure dead-letter rather than
        retry forever with an unrecorded count."""
        if self._write_meta(task_id, {"fail_count": fail_count}):
            return True
        try:
            with self.db.transaction():
                self.db.execute(
                    "UPDATE scheduled_tasks SET status = 'dead', "
                    "last_error = 'metadata write failed; dead-lettered "
                    "to avoid unbounded retries', updated_at = ? "
                    "WHERE task_id = ?", (time.time(), task_id))
        except Exception as exc:  # noqa: BLE001
            record_failure("scheduler.persist_fail_count", exc)
        self._emit("dead", {"task_id": task_id, "fail_count": fail_count,
                            "error": "metadata write failed"})
        return False

    @staticmethod
    def _row_metadata(row: dict[str, Any]) -> dict[str, Any]:
        """Parse a task row's metadata column into a dict (never raises)."""
        raw = row.get("metadata")
        if isinstance(raw, dict):
            return raw
        if isinstance(raw, str):
            try:
                parsed = json.loads(raw)
            except (ValueError, TypeError):
                return {}
            return parsed if isinstance(parsed, dict) else {}
        return {}

    def _write_meta(self, task_id: str, patch: dict[str, Any]) -> bool:
        """Atomically merge ``patch`` into metadata (single UPDATE
        with ``json_patch``).  ``fail_count`` is mirrored into its
        row column in the same statement.  Returns False and
        records the failure instead of swallowing it."""
        try:
            sets = ["metadata = json_patch("
                    "CASE WHEN json_valid(metadata) THEN metadata "
                    "ELSE '{}' END, ?)", "updated_at = ?"]
            args: list[Any] = [json.dumps(patch), time.time()]
            if "fail_count" in patch:
                sets.append("fail_count = ?")
                args.append(int(patch["fail_count"] or 0))
            args.append(task_id)
            with self.db.transaction():
                cur = self.db.execute(
                    f"UPDATE scheduled_tasks SET {', '.join(sets)} "
                    "WHERE task_id = ?", tuple(args))
            if not getattr(cur, "rowcount", 0):
                record_failure(
                    "scheduler.write_meta",
                    LookupError(f"no task {task_id!r} for metadata write"))
                return False
            return True
        except Exception as exc:  # noqa: BLE001 - surfaces, never silent
            record_failure("scheduler.write_meta", exc)
            _log.error("scheduler metadata write failed for %s: %s",
                       task_id, exc)
            if "fail_count" in patch:
                try:
                    with self.db.transaction():
                        self.db.execute(
                            "UPDATE scheduled_tasks SET fail_count = ? "
                            "WHERE task_id = ?",
                            (int(patch["fail_count"] or 0), task_id))
                    return True
                except Exception as exc2:  # noqa: BLE001
                    record_failure("scheduler.write_meta_column", exc2)
            return False

    # ── listeners (observability hooks) ──────────────────────────────────

    def add_listener(self, event: str, callback: Callable) -> None:
        """Subscribe to a scheduler event.

        Events: ``fired`` | ``failed`` | ``missed`` | ``dead`` |
        ``deferred`` | ``snoozed``.  The callback receives one dict
        payload; it may be a plain function or a coroutine function.
        A raising listener never breaks the scheduler.
        """
        with self._listeners_lock:
            cbs = self._listeners.setdefault(event, [])
            # Re-registering the same callback (wiring re-runs on
            # restart/reload) must not stack duplicates: unbounded
            # growth plus the listener firing N times per event.
            if callback not in cbs:
                cbs.append(callback)

    def remove_listener(self, event: str, callback: Callable) -> bool:
        """Unsubscribe.  Returns True when the callback was registered."""
        with self._listeners_lock:
            cbs = self._listeners.get(event, [])
            if callback in cbs:
                cbs.remove(callback)
                return True
            return False

    def _emit(self, event: str, payload: dict[str, Any]) -> None:
        """Fire listener callbacks for ``event``.  Never raises.

        Runs in the caller's context: coroutine callbacks are scheduled
        with ``asyncio.run`` only when no loop is running, otherwise they
        are left to the caller's loop via ``create_task`` guarded by a
        try/except — a listener must never break a firing.
        """
        with self._listeners_lock:
            callbacks = list(self._listeners.get(event, []))
        for cb in callbacks:
            try:
                if asyncio.iscoroutinefunction(cb):
                    try:
                        loop = asyncio.get_running_loop()
                    except RuntimeError:
                        loop = None
                    if loop is not None:
                        loop.create_task(cb(dict(payload)))
                    else:
                        asyncio.run(cb(dict(payload)))
                else:
                    cb(dict(payload))
            except Exception:  # noqa: BLE001 - listeners are telemetry
                _log.debug("scheduler listener %s failed", event, exc_info=True)

    # ── execution history ────────────────────────────────────────────────

    #: Run states that mean the firing never executed (AA-67).
    _NON_RUN_STATUSES = ("skipped", "missed", "suppressed", "throttled",
                         "parked", "quarantined", "interrupted",
                         "abandoned")

    def _record_run(self, task_id: str, started: float, seconds: float,
                    ok: bool, result: str, trigger_source: str,
                    status: str = "") -> None:
        """Land one row in ``task_runs``.  Never raises.

        ``status`` is the firing's true state: derived as ran/failed
        from ``ok`` for real executions; callers whose firing never
        executed pass skipped/missed/suppressed explicitly.  A
        non-run status can never be journaled as ok — the guard
        below forces ok off, so the ledger's success bit only ever
        describes a run that happened (AA-67).
        """
        status = (status or "").strip().lower()
        if status in self._NON_RUN_STATUSES:
            ok = False
        elif not status:
            status = "ran" if ok else "failed"
        try:
            from .department import record_scheduler_outcome
            record_scheduler_outcome(
                f"legacy_{status}", bool(ok),
                detail=f"{task_id}: {str(result)[:160]}",
                status=(None if ok else
                        "denied" if status in ("skipped", "suppressed",
                                               "parked")
                        else "stale" if status in ("missed",
                                                   "interrupted",
                                                   "abandoned")
                        else "errored"))
        except Exception:  # noqa: BLE001 - fail-open learning
            pass
        try:
            with self.db.transaction():
                self.db.execute(
                    """INSERT INTO task_runs
                       (id, task_id, started_at, finished_at, seconds, ok,
                        status, result, trigger_source)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (new_id("run"), task_id, started, started + seconds,
                     seconds, 1 if ok else 0, status,
                     ((result or "")[:self.result_limit]
                      if getattr(self, "result_limit", 2000) else
                      (result or "")), trigger_source),
                )
            self._prune_runs(task_id)
        except Exception:  # noqa: BLE001
            _log.debug("task_runs record failed for %s", task_id, exc_info=True)

    def _prune_runs(self, task_id: str) -> None:
        """Trim a task's history to ``run_history_limit`` rows
        (0 = unlimited, never prunes)."""
        if not getattr(self, "run_history_limit", 100):
            return
        try:
            with self.db.transaction():
                self.db.execute(
                    "DELETE FROM task_runs WHERE task_id = ? AND id NOT IN "
                    "(SELECT id FROM task_runs WHERE task_id = ? "
                    "ORDER BY started_at DESC LIMIT ?)",
                    (task_id, task_id, self.run_history_limit))
        except Exception:  # noqa: BLE001
            _log.debug("task_runs prune failed for %s", task_id, exc_info=True)

    def recent_runs(self, task_id: str, limit: int = 20) -> list[dict[str, Any]]:
        """Per-execution history for one task, newest first."""
        try:
            rows = self.db.query(
                "SELECT * FROM task_runs WHERE task_id = ? "
                "ORDER BY started_at DESC LIMIT ?",
                (task_id, int(limit) if int(limit) > 0 else -1))
        except Exception as exc:  # noqa: BLE001
            record_failure("scheduler.recent_runs", exc)
            return []
        out: list[dict[str, Any]] = []
        for r in rows:
            # Legacy rows (pre-AA-67) carry no status: derive it from
            # the ok bit.  New rows always carry their true state,
            # and ``ok`` reads True only for a run that executed and
            # succeeded — never for a skip/miss/suppression.
            status = (r.get("status") or "").strip().lower() or (
                "ran" if r.get("ok") else "failed")
            out.append({
                "task_id": r["task_id"],
                "started_at": r["started_at"],
                "seconds": round(float(r.get("seconds") or 0.0), 2),
                "ok": status == "ran" and bool(r.get("ok")),
                "status": status,
                "result": (r.get("result") or "")[:300],
                "trigger_source": r.get("trigger_source") or "",
            })
        return out

    @staticmethod
    def _is_heavy(metadata: dict[str, Any]) -> bool:
        """True when task metadata marks the task as heavy work.

        Explicit ``heavy: true`` wins; otherwise a numeric ``weight`` at
        or above :data:`HEAVY_WEIGHT_THRESHOLD` counts as heavy.  The
        default (no keys) is light, so reminders and notifications keep
        running under pressure.
        """
        if metadata.get("heavy"):
            return True
        try:
            weight = float(metadata.get("weight", 0.0) or 0.0)
        except (TypeError, ValueError):
            return False
        return weight >= HEAVY_WEIGHT_THRESHOLD

    @property
    def deferral_counts(self) -> dict[str, int]:
        """Per-task deferral counts for this session (heavy skips under pressure)."""
        return dict(self._deferrals)

    def eta_for(self, task_type: str,
                segments: dict[str, float] | None = None) -> str:
        """Honest banded ETA for a task type (#91).

        Every time promise ships a band, not a point:
        "ETA 4:30pm (range 4:15–4:50)". Bands widen after misses.
        Never raises.
        """
        try:
            from ..planning.estimates import eta_text
            return eta_text(task_type, segments)
        except Exception as exc:  # noqa: BLE001
            record_failure("scheduler.eta_estimate", exc)
            return "⏱️ estimate unavailable"

    def record_outcome(self, task_type: str, predicted_minutes: float,
                       actual_minutes: float) -> bool:
        """Feed a real task outcome into the estimate model (#91)."""
        try:
            from ..planning.estimates import record_actual
            return record_actual(task_type, predicted_minutes, actual_minutes)
        except Exception as exc:  # noqa: BLE001
            record_failure("scheduler.record_outcome", exc)
            return False

    def register_action(self, name: str, handler: Callable) -> int:
        """Register an action handler; parked tasks waiting on it
        revive to pending.  Returns how many revived."""
        self._action_handlers[name] = handler
        _log.info(f"Registered action handler: {name}")
        revived = 0
        try:
            rows = self.db.query(
                "SELECT task_id FROM scheduled_tasks "
                "WHERE status = 'parked' AND action = ?", (name,))
            for row in rows:
                with self.db.transaction():
                    cur = self.db.execute(
                        "UPDATE scheduled_tasks SET status = 'pending', "
                        "last_error = '', updated_at = ? "
                        "WHERE task_id = ? AND status = 'parked'",
                        (time.time(), row["task_id"]))
                    if getattr(cur, "rowcount", 0):
                        revived += 1
                        self._write_meta(row["task_id"],
                                         {"parked_reason": None})
                        self._emit("revived", {"task_id": row["task_id"],
                                               "action": name})
        except Exception as exc:  # noqa: BLE001
            record_failure("scheduler.register_revive", exc)
        return revived
