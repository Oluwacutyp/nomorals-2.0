"""Scheduler: durable cron-style jobs, run in-process.

Schedule kinds, parsed from one flexible spec string:

* ``at 2026-09-12 09:00`` (or ISO ``2026-09-12T09:00``) — one-shot
* ``every 30m`` / ``2h`` / ``45s`` — repeating interval
* ``daily 22:00`` (or just ``22:00``) — repeating wall-clock time
* ``daily 22:00 America/New_York`` — daily in a specific IANA timezone
* ``cron 0 22 * * *`` (or bare ``0 22 * * *``) — standard cron expression,
  extended: ``L`` (last day of month), ``LW`` (last weekday), ``15W``
  (weekday nearest the 15th), ``5#3`` (3rd Friday), ``5L`` (last Friday),
  ``?`` (no specific value), day names (``MON-FRI``)
* ``rrule FREQ=WEEKLY;BYDAY=MO,WE`` — RFC 5545 recurrence (calendar-grade:
  "2nd Tuesday" = ``FREQ=MONTHLY;BYDAY=2TU``, "last Friday" =
  ``FREQ=MONTHLY;BYDAY=FR;BYSETPOS=-1``)

Three payload kinds:

* ``message`` — send text to the owner on every live channel (via Notifier)
* ``tool``    — call any registered tool with JSON args
* ``command`` — run a shell command through the sandboxed shell tool

Execution policies (per-job data, not code branches):

* **Dependencies** — ``depends_on`` accepts one job id or a list; it fires
  when the dependency gate opens under ``depends_policy``:
  ``all_ok`` (every dependency's last run succeeded),
  ``any_ok`` (at least one did), ``latest_ok`` (the most recent run among
  them succeeded).
* **Retries** — ``max_retries`` + ``retry_delay`` with a selectable
  ``backoff`` strategy: ``constant`` | ``linear`` | ``exponential``
  (default), capped at ``backoff_max_s``, with ``backoff_jitter``
  fractional jitter.  Native implementation, no external deps.
* **Missed-fire policy** — when a firing is missed (bot down, tick
  stalled, pressure deferral), ``missed_fire_policy`` decides:
  ``fire_now`` (coalesce and run once), ``skip`` / ``next_only``
  (drop it without running — the next firing lands on the schedule's
  own clock, the first firing after now on the grid the missed
  firing sat on, so a miss never shifts the phase).
* **Overlap policy** — when a job is due while its previous run is still
  executing: ``concurrent`` (run anyway), ``skip`` (drop this firing),
  ``queue`` (leave for the next tick).
* **Run timeout** — ``run_timeout_s`` is a *silence window* (0 = the
  scheduler default), not a wall-clock cap on legitimate work.  The
  scheduler hands the job a progress reporter
  (:func:`current_progress_reporter` / :func:`note_progress`); the
  deadline extends only when the reported value ADVANCES (pages
  read, rows processed, phase changed).  A heartbeat proves the
  thread is alive, not that it is progressing — a heartbeat with a
  frozen value never extends the deadline.  A worker silent for a
  whole window is abandoned; a worker whose value keeps moving is
  slow, not stuck, and is never abandoned for being slow.  An
  abandoned run records status ``abandoned`` — never ``failed``:
  the job didn't fail, the system gave up on it, and the worker may
  still be running.  On abandonment the stuck call is diagnosed by
  error intelligence and the self-heal executor attempts recovery
  of the wedged subsystem, with the outcome recorded.
* **Detached long jobs** — a job that cannot report progress (e.g.
  a long read with no per-unit callback) declares ``detached`` on
  its row: it runs off the tick loop on its own thread, never on
  the tick's worker, and is never abandoned for being slow.  Its
  completion is recorded when it finishes.  The tick loop is never
  blocked forever by a stuck tool or command.
* **Resource-aware** — pass a ``resources`` advisor (duck-typed
  ``consult() -> dict``, e.g. the injected ``ResourceManager``); heavy
  jobs (``heavy=True`` or ``weight >= HEAVY_WEIGHT_THRESHOLD``) defer
  under pressure — never dropped, retried on later ticks.
* **Real concurrency** — each tick dispatches due jobs onto a bounded
  worker pool (``max_concurrent`` threads); jobs genuinely overlap, a
  stuck job no longer stalls the tick loop or the redelivery sweep, and
  ``overlap_policy=concurrent`` actually runs concurrently.  The pool is
  per-tick (no leaked threads, no exit hangs); the tick still returns
  every outcome, in dispatch order.
* **Run-history retention** — ``schedule_runs`` is pruned to the last
  ``run_history_limit`` rows per job (default 200), so years of uptime
  don't grow the table forever.
* **Blackout dates** — per-job ``blackout_dates`` (``YYYY-MM-DD`` list,
  evaluated in the job's timezone): a due firing on a blackout day is
  skipped without running, journaled, and the schedule advances.
* **Start jitter** — ``start_jitter_s`` spreads a job's first firing by a
  random 0..N seconds (systemd ``RandomizedDelaySec``), so a fleet of
  jobs created together doesn't thundering-herd the first tick.

Jobs live in the ``schedule_jobs`` table (migration 15, upgraded by 81
and 85): a restart resumes them, a disabled job stays put, and one-shot
jobs disable themselves after firing.  Every execution lands one row in
``schedule_runs``; every run is journaled to the autonomy ledger; and
``scheduler.job.started`` / ``scheduler.job.finished`` events go out on
the global event bus so other systems (triggers, the ledger, the
timeline) can react — cross-system triggering for real.  The tick loop
runs on a daemon thread and every due job's outcome is published through
the Notifier, so alerts are durable and multi-channel.
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import random
import re
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..core.errors import AmbiguousRef
from ..core.events import Event, global_bus
from ..core.ids import min_unique_prefix_len, new_id, resolve_id_prefix
from ..core.logging_setup import get_logger
from ..core.policy import Capability, CapabilitySet
from ..core.progress import (
    current_worker_abandoned as _current_worker_abandoned,
)
from ..core.progress import (
    describe_for as _describe_progress_for,
    register_worker as _register_progress_worker,
    snapshot_for as _snapshot_progress_for,
    unregister_worker as _unregister_progress_worker,
)
from ..scheduler.recurrence import (
    CronSpec,
    cron_matches as _rec_cron_matches,
    next_cron as _rec_next_cron,
    parse_rrule as _rec_parse_rrule,
)
from .autonomy_ledger import record_ledger
from .failures import record_failure
from .notifier import Notifier

_log = get_logger(__name__)

__all__ = [
    "Scheduler",
    "parse_schedule_spec",
    "parse_relative",
    "HEAVY_WEIGHT_THRESHOLD",
    "MISSED_FIRE_POLICIES",
    "OVERLAP_POLICIES",
    "BACKOFF_STRATEGIES",
    "DEPENDS_POLICIES",
]

# ── execution policies (per-job data) ────────────────────────────────────────

#: What to do with a missed firing.
MISSED_FIRE_POLICIES = frozenset({"fire_now", "skip", "next_only"})
#: What to do when a job is due but its previous run is still executing.
OVERLAP_POLICIES = frozenset({"concurrent", "skip", "queue"})
#: Retry-delay strategies.
BACKOFF_STRATEGIES = frozenset({"constant", "linear", "exponential"})
#: How a multi-job depends_on list gates firing.
DEPENDS_POLICIES = frozenset({"all_ok", "any_ok", "latest_ok"})

#: Metadata ``weight`` at or above this value marks a job as heavy.
HEAVY_WEIGHT_THRESHOLD = 1.0

#: A job this late (seconds) is merely late, not missed — it runs normally.
#: Older than this, the job's ``missed_fire_policy`` decides.
MISSED_GRACE_SECONDS = 300.0

#: How a scheduled tool/command call is granted (CR-9, new user rule:
#: both options exist, default safe). ``"minimal"`` (default) derives a
#: named, minimal grant from the job's declared tool — exactly the
#: capability that tool declares, nothing more; an unknown tool, a tool
#: with no capability, or ``capability="owner"`` (not a real capability)
#: gets ``CapabilitySet.none()`` (deny-closed). ``"all"`` is the legacy
#: ``CapabilitySet.all()`` grant, available only as an explicit opt-in
#: for jobs that genuinely need it — it is the unsafe option and is
#: logged every time it is used.
SCHEDULER_GRANT_MODES = frozenset({"minimal", "all"})
DEFAULT_TOOL_GRANT_MODE = "minimal"

#: A firing claim goes stale after this long without a heartbeat
#: (H-25): a dead driver's claim can then be stolen by the next tick.
FIRING_CLAIM_STALE_AFTER_S = 300.0


#: Words the schedule surfaces (chat ``/schedule``, ``nm schedule``)
#: accept for the ``routine`` option and the ``routine`` edit verb.
ROUTINE_ON_WORDS = frozenset({"on", "true", "yes", "1"})
ROUTINE_OFF_WORDS = frozenset({"off", "false", "no", "0"})


def parse_routine_word(value: Any) -> bool | None:
    """Parse a routine on/off word: True, False, or None for garbage.

    One parser for every surface so the chat command, the CLI mirror,
    and any future surface accept exactly the same words — and reject
    exactly the same garbage (never a silent coercion).
    """
    word = str(value or "").strip().lower()
    if word in ROUTINE_ON_WORDS:
        return True
    if word in ROUTINE_OFF_WORDS:
        return False
    return None


def _legacy_routine_from_name(name: Any) -> bool:
    """The PRE-#71 routine classification: a name-substring rule.

    .. deprecated:: Pass #71

    Routine classification is now the job's first-class ``routine``
    field.  This function survives for exactly ONE purpose: the
    one-time backfill of rows persisted before the field existed, so a
    pre-flag database keeps the classification it had on day one.  It
    is never consulted for a job that carries the field — renaming a
    job cannot reclassify it.
    """
    lname = str(name or "").lower()
    return "tick" in lname or "heartbeat" in lname or "sweep" in lname


def _declared_failure(value: Any) -> str | None:
    """The error text a tool/command result VALUE declares, or None.

    The tool registry's outcome only vouches for the call machinery
    (tool found, capability allowed, function returned); tools across
    this codebase declare their own failure in the returned dict:

    * ``{"ok": False, ...}`` — the operation did not succeed; the
      error text rides in ``error`` (or ``reason``, or
      ``skipped_reason`` — a tool that failed by skipping with a
      named reason declares through that reason, so the alert
      carries the cause instead of falling back to the whole
      rendered dict).  An ``ok`` of exactly ``False`` declares
      failure no matter what else the dict carries; an ``ok`` of
      ``True`` declares success even when an ``error`` note rides
      along (a partial sub-failure the tool already accounted for).
    * ``{"error": <truthy>}`` with NO ``ok`` key — the bare-error
      shape (argument/lookup failures: cipher, deals, delivery).

    Anything else declares nothing: dicts with neither key, non-dict
    values, strings.  Command payloads declare separately through
    ``exit_code``/``timed_out`` in :meth:`Scheduler._run_command`.
    """
    if not isinstance(value, dict):
        return None
    if value.get("ok") is False:
        return str(value.get("error") or value.get("reason")
                   or value.get("skipped_reason") or "")
    if "ok" not in value and value.get("error"):
        return str(value.get("error"))
    return None


class _DeclaredFailure(RuntimeError):
    """A job failure the payload's own result value declared.

    Raised by the payload runners when a tool/command result declares
    its own failure (see :func:`_declared_failure`), as opposed to the
    call machinery failing (registry Err, raised exception, timeout).
    The distinction matters exactly once: the run RECORDS failed
    identically either way, but a declared failure is the job's own
    report — and routine jobs are the self-reporting class whose
    generic scheduler alert stays silent (their owning systems
    publish their own events; the immune sampler's contract is the
    canonical case).  A machinery failure has no other reporter, so
    it pages as it always has.
    """


def _backoff_delay(
    strategy: str,
    base_delay: float,
    attempt: int,
    *,
    max_s: float = 3600.0,
    jitter: float = 0.25,
    rng: random.Random | None = None,
) -> float:
    """Native retry-delay computation for one attempt (1-based).

    ``constant`` → base every time; ``linear`` → base × attempt;
    ``exponential`` → base × 2^(attempt-1).  The result is capped at
    ``max_s`` and perturbed by ±``jitter`` fractionally so a fleet of
    failed jobs does not retry in lockstep.  Never raises; floors at 1s.
    """
    strategy = (strategy or "exponential").strip().lower()
    base = max(1.0, float(base_delay or 1.0))
    attempt = max(1, int(attempt or 1))
    if strategy == "constant":
        delay = base
    elif strategy == "linear":
        delay = base * attempt
    else:  # exponential (and any unknown value degrades to it, loudly)
        if strategy != "exponential":
            _log.warning("unknown backoff strategy %r — using exponential",
                         strategy)
        delay = base * (2.0 ** (attempt - 1))
    delay = min(delay, max(1.0, float(max_s or 1.0)))
    jitter = min(0.9, max(0.0, float(jitter or 0.0)))
    if jitter > 0:
        r = rng if rng is not None else random
        factor = 1.0 + (r.random() * 2.0 - 1.0) * jitter
        delay = delay * max(0.1, factor)
    return max(1.0, delay)


class ProgressReporter:
    """The SELF-REPORT channel a running job may use — NOT progress.

    A job emitting its own progress is the basic version, and this
    channel is exactly that: the job calls :meth:`report` at its own
    checkpoints.  It is recorded for diagnosis only and NEVER extends
    the deadline — only the OBSERVED position in the progress ledger
    (``nomorals.core.progress``: the system's own organs reporting
    their own activity) extends it.  A job that self-reports with a
    frozen observed position is abandoned, however often it reports.

    Progress means a reported value that ADVANCES (pages read, rows
    processed, bytes written, phase changed) — not aliveness.  A
    heartbeat proves the thread is still running; a thread can
    heartbeat forever while stuck in a loop, so a heartbeat is
    explicitly NOT progress: :meth:`heartbeat` stamps aliveness only
    and never moves the value.

    The scheduler creates one per worker run and binds it to the
    worker thread (see :func:`current_progress_reporter`).  A job
    that cannot report at all (e.g. a long read with no per-unit
    callback) is silent — it runs DETACHED from the tick loop
    instead, never on the tick's worker (see ``detached`` on the job
    row).
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._value: Any = None
        self._has_value = False
        self._value_at = time.monotonic()
        self._last_heartbeat_at = time.monotonic()

    def report(self, value: Any) -> None:
        """Record a self-reported progress value.

        Recorded for diagnosis only.  This NEVER extends the
        deadline — only the observed position in the progress ledger
        does.  A job that self-reports with a frozen observed
        position is abandoned.
        """
        with self._lock:
            self._value = value
            self._has_value = True
            self._value_at = time.monotonic()

    def heartbeat(self) -> None:
        """Record aliveness only.  This is NOT progress and never
        extends the deadline — a thread heartbeating with a frozen
        value is stuck, not slow."""
        with self._lock:
            self._last_heartbeat_at = time.monotonic()

    def snapshot(self) -> tuple[Any, bool, float]:
        """``(value, has_value, value_at_monotonic)``."""
        with self._lock:
            return self._value, self._has_value, self._value_at


_progress_local = threading.local()


def current_progress_reporter() -> ProgressReporter | None:
    """The progress reporter for the job running on this thread.

    None outside a guarded worker run.  The job calls
    ``reporter.report(value)`` at natural checkpoints; the value
    must ADVANCE — reporting the same value again is a frozen value,
    not progress.
    """
    return getattr(_progress_local, "reporter", None)


def note_progress(value: Any) -> None:
    """Self-report progress from the job running on this thread.

    No-op outside a guarded worker run.  Recorded for diagnosis
    only — this NEVER extends the deadline.  Only the observed
    position in the progress ledger (the system's own organs
    reporting their own activity) extends it.  The value is whatever
    the job's natural checkpoint measures (pages read, rows
    processed, bytes written, phase changed).
    """
    reporter = current_progress_reporter()
    if reporter is not None:
        reporter.report(value)


def note_worker_heartbeat() -> None:
    """Record aliveness from the job running on this thread.

    No-op outside a guarded worker run.  A heartbeat is NOT progress:
    it never extends the deadline.  Use it only to say the thread is
    alive between checkpoints; the value is what counts.
    """
    reporter = current_progress_reporter()
    if reporter is not None:
        reporter.heartbeat()


def current_worker_abandoned() -> bool:
    """True when the scheduler has abandoned the job on this thread.

    Loops check this at natural checkpoints and unwind promptly with
    an honest partial result instead of lingering — an abandoned
    worker is never stopped by Python, but it can stop itself.  The
    flag is set on the worker thread by ``_record_abandoned``; the
    implementation lives in ``nomorals.core.progress`` (no scheduler
    import needed, so any loop in the repo can check it).
    """
    return _current_worker_abandoned()


def _parse_depends(raw: Any) -> list[str]:
    """Normalize ``depends_on`` to a list of job ids.

    Accepts a single id, a comma-separated string, a JSON list string, or
    a real list.  Never raises — garbage becomes an empty list (and the
    gate then treats "no dependencies" as open, matching history).

    Adjudication (Pass 3, the #174 inversion): a *bracketed* value that
    is not a parseable JSON list is garbage, not a lone id — ``add()``
    validates bare ids at creation and stores canonical JSON, so a
    stored value starting with "[" was meant as a list.  The old
    fallthrough returned the whole string as one dependency id, and
    ``_dependency_ok`` then kept the gate shut forever on an id that
    can never exist — exactly backwards from the contract above.  A
    bare (non-bracketed) string stays a single id: that form is
    documented, and creation-time validation is where a bad one is
    rejected.
    """
    if not raw:
        return []
    if isinstance(raw, (list, tuple)):
        return [str(x).strip() for x in raw if str(x).strip()]
    text = str(raw).strip()
    if not text:
        return []
    if text.startswith("["):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, list):
                return [str(x).strip() for x in parsed if str(x).strip()]
        except (ValueError, TypeError) as exc:
            record_failure("scheduler.parse_depends_json", exc)
        return []
    if "," in text:
        return [p.strip() for p in text.split(",") if p.strip()]
    return [text]

_INTERVAL_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(s|m|h|d|sec|min|mins|hr|hrs|hours?|days?|seconds?|minutes?)\s*$", re.IGNORECASE)
_TIME_RE = re.compile(r"^\s*(\d{1,2}):(\d{1,2})\s*$")
_UNIT_SECONDS = {
    "s": 1, "sec": 1, "secs": 1, "second": 1, "seconds": 1,
    "m": 60, "min": 60, "mins": 60, "minute": 60, "minutes": 60,
    "h": 3600, "hr": 3600, "hrs": 3600, "hour": 3600, "hours": 3600,
    "d": 86400, "day": 86400, "days": 86400,
}
# cron: 5 fields (minute hour day month weekday)
_CRON_RE = re.compile(
    r"^\s*(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)\s*$"
)
# IANA timezone-ish: letters, digits, underscore, slash, hyphen, plus
_TZ_RE = re.compile(r"^[A-Za-z0-9_+\-]+(/[A-Za-z0-9_+\-]+)*$")


def parse_schedule_spec(spec: str) -> tuple[str, Any]:
    """Parse a schedule spec → (kind, detail).

    kind: ``at`` (detail = unix ts) | ``every`` (detail = seconds) |
    ``daily`` (detail = "HH:MM" or "HH:MM <tz>") |
    ``cron`` (detail = cron expression string) |
    ``rrule`` (detail = RRULE string, e.g. ``FREQ=WEEKLY;BYDAY=MO``)

    Natural relative forms ("in 20 minutes", "in 2 hours") parse to
    ``("at", now + seconds)`` — the "alert me in X minutes" phrasing the
    router must recognize as a scheduler request.
    """
    s = (spec or "").strip()
    if not s:
        raise ValueError("empty schedule spec")
    lowered = s.lower()

    if lowered.startswith("in "):
        return "at", time.time() + parse_relative(s)

    if lowered.startswith("at "):
        ts = _parse_timestamp(s[3:].strip())
        return "at", ts
    if lowered.startswith("every "):
        return "every", _parse_interval(s[6:].strip())
    if lowered.startswith("daily "):
        return "daily", _parse_daily_spec(s[6:].strip())
    if lowered.startswith("cron "):
        return "cron", _parse_cron(s[5:].strip())
    if lowered.startswith("rrule "):
        return "rrule", _parse_rrule_spec(s[6:].strip())
    # bare forms: "22:00" → daily, "30m" → every, ISO timestamp → at,
    # "0 22 * * *" → cron
    if _TIME_RE.match(s):
        return "daily", _parse_hhmm(s)
    # bare "HH:MM <tz>"
    parts = s.split()
    if len(parts) == 2 and _TIME_RE.match(parts[0]) and _TZ_RE.match(parts[1]):
        return "daily", _parse_daily_spec(s)
    if _INTERVAL_RE.match(s):
        return "every", _parse_interval(s)
    if _CRON_RE.match(s):
        try:
            return "cron", _parse_cron(s)
        except ValueError:
            _log.debug("scheduler: %r matched cron shape but did not parse; trying timestamp", s)
    # bare RRULE: "FREQ=WEEKLY;BYDAY=MO" (or "RRULE:FREQ=...")
    if re.match(r"(?i)^(?:RRULE:)?FREQ=", s):
        return "rrule", _parse_rrule_spec(s)
    ts = _parse_timestamp(s)
    return "at", ts


# ── natural relative times ──────────────────────────────────────────────
# "in 20 minutes", "in 3 hours", "in 45 seconds", "in 2 days",
# "in a minute", "in an hour" → seconds. This is the phrasing users
# actually say ("alert me in 20 minutes") and the standing gap where the
# phone bot didn't recognize it as a scheduler request.

_RELATIVE_RE = re.compile(
    r"^in\s+(?:(\d+(?:\.\d+)?)\s*|an?\s+)"
    r"(second|minute|hour|day|week)s?\b", re.IGNORECASE)

_RELATIVE_UNIT_S = {
    "second": 1.0, "minute": 60.0, "hour": 3600.0,
    "day": 86400.0, "week": 604800.0,
}


def parse_relative(text: str) -> float:
    """Parse "in N <unit>" → seconds from now. Raises ValueError if not."""
    s = (text or "").strip()
    m = _RELATIVE_RE.match(s)
    if not m:
        raise ValueError(f"not a relative time: {text!r}")
    amount = float(m.group(1)) if m.group(1) is not None else 1.0
    unit = m.group(2).lower()
    seconds = amount * _RELATIVE_UNIT_S[unit]
    if seconds <= 0:
        raise ValueError(f"non-positive relative time: {text!r}")
    return seconds


def _parse_timestamp(text: str) -> float:
    text = text.strip()
    for fmt in (
        "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M", "%Y-%m-%d", "%m/%d/%Y %H:%M", "%m/%d/%Y",
    ):
        try:
            parsed = datetime.strptime(text, fmt)
            if parsed.year < 1000:  # "%m/%d/%Y" already has a year
                parsed = parsed.replace(year=datetime.now().year)
            return parsed.timestamp()
        except ValueError:
            continue
    raise ValueError(f"could not parse a time from {text!r}")


def _parse_interval(text: str) -> float:
    match = _INTERVAL_RE.match(text)
    if not match:
        raise ValueError(f"could not parse an interval from {text!r}")
    value = float(match.group(1))
    unit = match.group(2).lower()
    if unit not in _UNIT_SECONDS:
        raise ValueError(f"unknown interval unit {unit!r}")
    seconds = value * _UNIT_SECONDS[unit]
    if seconds < 10:
        raise ValueError("intervals must be at least 10 seconds")
    return seconds


def _parse_hhmm(text: str) -> str:
    match = _TIME_RE.match(text)
    if not match:
        raise ValueError(f"expected HH:MM, got {text!r}")
    hour, minute = int(match.group(1)), int(match.group(2))
    if hour > 23 or minute > 59:
        raise ValueError(f"not a valid time: {text!r}")
    return f"{hour:02d}:{minute:02d}"  # pads "9:5" → "09:05"


def _parse_daily_spec(text: str) -> str:
    """Parse ``HH:MM [timezone]`` → ``"HH:MM"`` or ``"HH:MM <tz>"``.

    The timezone must be a valid IANA name (validated eagerly so a
    typo fails at schedule time, not at 3am).
    """
    parts = text.strip().split()
    if not parts:
        raise ValueError("expected HH:MM [timezone]")
    hhmm = _parse_hhmm(parts[0])
    if len(parts) == 1:
        return hhmm
    tz = " ".join(parts[1:])
    # allow one slash-separated IANA name; reject junk early
    if not _TZ_RE.match(tz):
        raise ValueError(f"not a valid timezone: {tz!r}")
    try:
        ZoneInfo(tz)
    except ZoneInfoNotFoundError:
        raise ValueError(f"unknown timezone {tz!r}; expected an IANA name like 'Africa/Lagos'")
    return f"{hhmm} {tz}"


def _split_daily_detail(detail: str) -> tuple[str, str]:
    """Split a daily detail ``"HH:MM"`` / ``"HH:MM <tz>"`` → (hhmm, tz)."""
    parts = str(detail or "").strip().split(None, 1)
    hhmm = parts[0] if parts else "00:00"
    tz = parts[1].strip() if len(parts) > 1 else ""
    return hhmm, tz


def _next_daily(hhmm: str, now: datetime, timezone: str = "") -> float:
    """Next wall-clock ``HH:MM`` at/after ``now``.

    ``hhmm`` may itself carry a trailing IANA timezone
    (``"22:00 America/New_York"``); the explicit ``timezone`` argument
    wins when both are given.  An empty timezone means server-local.
    """
    # detail may embed the tz: "22:00 America/New_York"
    embedded_hhmm, embedded_tz = _split_daily_detail(hhmm)
    tz_name = (timezone or "").strip() or embedded_tz
    if tz_name:
        try:
            tz = ZoneInfo(tz_name)
        except ZoneInfoNotFoundError:
            _log.warning("scheduler: unknown timezone %r, using local", tz_name)
            tz = None
        if tz is not None:
            # do the wall-clock math in the target zone
            now_tz = now.astimezone(tz)
            hour, minute = (int(x) for x in embedded_hhmm.split(":"))
            candidate = now_tz.replace(hour=hour, minute=minute,
                                       second=0, microsecond=0)
            if candidate <= now_tz:
                candidate += timedelta(days=1)
            return candidate.timestamp()
    hour, minute = (int(x) for x in embedded_hhmm.split(":"))
    candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate <= now:
        candidate += timedelta(days=1)
    return candidate.timestamp()


def _rrule_next(spec: str, dtstart_ts: float, after_ts: float,
                timezone: str = "") -> float | None:
    """Next RRULE occurrence strictly after ``after_ts`` (unix ts).

    The series is anchored at ``dtstart_ts`` (the job's creation time);
    both are evaluated in ``timezone`` when given.  Returns None when the
    series is exhausted (COUNT reached / UNTIL passed).
    """
    tz: Any = None
    if (timezone or "").strip():
        try:
            tz = ZoneInfo(timezone.strip())
        except ZoneInfoNotFoundError:
            _log.warning("scheduler: unknown timezone %r, using local",
                         timezone)
    dtstart = datetime.fromtimestamp(dtstart_ts, tz=tz)
    after = datetime.fromtimestamp(after_ts, tz=tz)
    rule = _rec_parse_rrule(spec, dtstart)
    nxt = rule.after(after)
    return nxt.timestamp() if nxt is not None else None


_BLACKOUT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _parse_blackout_dates(raw: Any) -> list[str]:
    """Validate ``blackout_dates`` → sorted list of ``YYYY-MM-DD``.

    Accepts a list/tuple, a comma-separated string, or a JSON list
    string.  Raises ValueError on malformed dates (fail at schedule
    time, not on a blackout morning).
    """
    if not raw:
        return []
    if isinstance(raw, str):
        text = raw.strip()
        if text.startswith("["):
            try:
                parsed = json.loads(text)
                items = parsed if isinstance(parsed, list) else [parsed]
            except (ValueError, TypeError):
                raise ValueError(f"bad blackout_dates JSON: {raw!r}")
        else:
            items = [p.strip() for p in text.split(",")]
    elif isinstance(raw, (list, tuple)):
        items = list(raw)
    else:
        raise ValueError(f"bad blackout_dates: {raw!r}")
    out: list[str] = []
    for item in items:
        day = str(item or "").strip()
        if not day:
            continue
        if not _BLACKOUT_RE.match(day):
            raise ValueError(f"blackout date must be YYYY-MM-DD, got {day!r}")
        try:
            datetime.strptime(day, "%Y-%m-%d")
        except ValueError:
            raise ValueError(f"not a real date: {day!r}")
        out.append(day)
    return sorted(set(out))


# ── cron ─────────────────────────────────────────────────────────────────

def _parse_cron_field(field: str, lo: int, hi: int) -> set[int]:
    """Parse one cron field → set of matching ints.

    Supports ``*``, ``*/n``, ``a,b,c``, ``a-b``, ``a-b/n``, and literals.
    """
    field = field.strip()
    out: set[int] = set()
    if field == "*":
        return set(range(lo, hi + 1))
    for part in field.split(","):
        part = part.strip()
        if not part:
            continue
        step = 1
        if "/" in part:
            part, step_s = part.split("/", 1)
            step = int(step_s)
            if step < 1:
                raise ValueError(f"bad cron step in {field!r}")
        if part == "*" or part == "":
            lo_p, hi_p = lo, hi
        elif "-" in part:
            a_s, b_s = part.split("-", 1)
            lo_p, hi_p = int(a_s), int(b_s)
        else:
            lo_p = hi_p = int(part)
        if lo_p < lo or hi_p > hi or lo_p > hi_p:
            raise ValueError(f"cron value out of range in {field!r}")
        out.update(range(lo_p, hi_p + 1, step))
    if not out:
        raise ValueError(f"empty cron field {field!r}")
    return out


def _parse_cron(expr: str) -> str:
    """Validate a 5-field cron expression → normalized string.

    Fields: minute hour day month weekday.  Weekday 0 and 7 both mean
    Sunday.  Extended fields supported: ``L``, ``LW``, ``nW``, ``n#k``,
    ``nL``, ``?``, day names.  Returns the canonical
    ``"m h dom mon dow"`` string.
    """
    return CronSpec(expr).expression


def _cron_matches(expr: str, dt: datetime) -> bool:
    """True if ``dt`` (minute precision) matches the cron expression."""
    return _rec_cron_matches(expr, dt)


def _next_cron(expr: str, now: datetime, timezone: str = "") -> float:
    """Next minute strictly after ``now`` matching the cron expression.

    The expression is parsed once (not per probed minute) and the
    wall-clock scan runs in ``timezone`` when given (DST-safe).
    """
    return _rec_next_cron(expr, now, timezone)


def _parse_rrule_spec(text: str) -> str:
    """Validate an RRULE body → normalized rule string.

    Raises ValueError on garbage.  A leading ``RRULE:`` (iCalendar
    property form) is tolerated and stripped.
    """
    text = (text or "").strip()
    if text.upper().startswith("RRULE:"):
        text = text[6:].strip()
    _rec_parse_rrule(text, datetime.now())  # validate eagerly
    return text


def _like_escape(text: str) -> str:
    """Escape SQL LIKE wildcards so a job ref is matched literally."""
    return (text.replace("\\", "\\\\")
                .replace("%", "\\%")
                .replace("_", "\\_"))


def _profile_name(context: Any) -> str:
    """Runtime profile: termux | laptop | workstation (default).

    ``NM_PROFILE`` wins, then ``settings.profile`` — the same dial the
    profile-aware runtime uses.  The scheduler uses it to gate default
    parallelism instead of designing down to the weakest machine.
    """
    env = (os.environ.get("NM_PROFILE") or "").strip().lower()
    if env:
        return env
    try:
        prof = getattr(getattr(context, "settings", None), "profile", "")
        if prof:
            return str(prof).strip().lower()
    except Exception as exc:  # noqa: BLE001
        record_failure("scheduler.profile_name", exc)
    return "workstation"


class Scheduler:
    """Owns the schedule_jobs table and the tick loop.

    Concurrency shape (2026-11-21, wedge real fix): the tick
    dispatches due jobs onto a bounded worker pool (``max_concurrent``
    threads, 2 on EC2) and waits for every dispatched job — so a slow
    job delays the tick's return but never blocks another job's
    execution: the pool runs them concurrently, and the fast job
    finishes while the slow one is still running. There is no shared
    queue to replace. The serialisation that used to wedge the queue
    was the single-writer DB actor, not this pool: a job holding a
    write transaction stalled every other job's writes. Jobs that
    must complete under a wedged writer bound their own write waits
    (see :meth:`Database.write_timeout`) instead of relying on the
    scheduler to save them.
    """

    def __init__(self, context: Any, *, gateway: Any = None,
                 tick_seconds: float = 20.0, max_concurrent: int | None = None,
                 wall_seconds: float = 300.0,
                 redeliver_interval: float = 120.0,
                 resources: Any = None,
                 missed_grace_s: float = MISSED_GRACE_SECONDS,
                 run_history_limit: int = 200,
                 tool_grant_mode: str = DEFAULT_TOOL_GRANT_MODE,
                 mission_runner: Any = None) -> None:
        self.context = context
        self.db = getattr(context, "db", None)
        self.notifier = Notifier(context, gateway=gateway)
        self.tick_seconds = max(5.0, float(tick_seconds))
        # Profile-gated parallelism instead of designing down: the phone
        # (termux) runs one job at a time; bigger machines keep the default.
        # An explicit max_concurrent always wins.
        if max_concurrent is None:
            max_concurrent = 1 if _profile_name(context) == "termux" else 2
        self.max_concurrent = max(1, int(max_concurrent))
        #: Default per-execution wall-clock cap (seconds).  Enforced for
        #: real in _execute — a job may override it with run_timeout_s.
        self.wall_seconds = max(10.0, float(wall_seconds))
        #: how often the tick loop sweeps the notification redelivery
        #: queue (throttled: one sweep per interval, not per tick).
        self.redeliver_interval = max(15.0, float(redeliver_interval))
        #: Optional resource advisor (duck-typed: consult() -> dict with
        #: ok/throttled/reasons).  Injected by L7 entry points; heavy jobs
        #: defer (never drop) while it reports pressure.
        self._resources = resources
        #: Grace window: a job this late is merely late, not missed.
        self.missed_grace_s = max(0.0, float(missed_grace_s))
        #: Per-job run-history retention: schedule_runs keeps this many
        #: rows per job (K8s successfulJobsHistoryLimit, but per job).
        self.run_history_limit = max(1, int(run_history_limit or 200))
        self.tool_grant_mode = (str(tool_grant_mode or "minimal").strip().lower()
                                if str(tool_grant_mode or "minimal").strip().lower()
                                in SCHEDULER_GRANT_MODES else "minimal")
        #: Optional MissionRunner for the tick-time watchdog (H-25):
        #: when set, each tick runs ``health()`` + ``self_heal()`` on
        #: stuck missions. None = no mission watchdog on this tick.
        self.mission_runner = mission_runner
        #: Consecutive tick-query failures + whether the owner was
        #: alerted about them (H-25: transient vs fatal, re-queue/alert).
        self._tick_query_failures = 0
        self._tick_query_alerted = False
        self.tool_grant_mode = (str(tool_grant_mode or "minimal").strip().lower()
                                if str(tool_grant_mode or "minimal").strip().lower()
                                in SCHEDULER_GRANT_MODES else "minimal")
        #: Optional MissionRunner for the tick-time watchdog (H-25):
        #: when set, each tick runs ``health()`` + ``self_heal()`` on
        #: stuck missions. None = no mission watchdog on this tick.
        self.mission_runner = mission_runner
        #: Consecutive tick-query failures + whether the owner was
        #: alerted about them (H-25: transient vs fatal, re-queue/alert).
        self._tick_query_failures = 0
        self._tick_query_alerted = False
        self._ensure_blackout_column()
        self._ensure_routine_column()
        self._ensure_run_status_column()
        self._ensure_claim_column()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._running_jobs = 0
        self._lock = threading.Lock()
        #: job ids with a run in flight right now (overlap policies).
        self._active: set[str] = set()
        #: Abandoned workers, by job id — daemon threads a timed-out
        #: run left behind (2026-11-11 scheduler incident: repeated
        #: timeouts silently piled them up while each kept holding
        #: locks/CPU).  Each entry: {"thread", "started_at",
        #: "last_stack", "timeout_s"}.  Pruned on access — an entry
        #: whose thread has since died is history, not a live pile-up.
        self._abandoned: dict[str, list[dict[str, Any]]] = {}
        #: Live payload threads are BOUNDED (2026-12-08 OOM incident:
        #: the box ran out of threads and a starved worker.start()
        #: crashed the catch-up).  ``_payload_in_flight`` counts
        #: payload worker threads currently running; it is reserved
        #: under ``_payload_start_lock`` before the thread starts and
        #: released in a finally after the join, so the count is
        #: exact.  ``_max_total_abandoned`` caps live abandoned
        #: workers across ALL jobs — the per-job ghost gate alone
        #: cannot stop different jobs piling them up.  Total live
        #: payload-origin threads are therefore bounded by
        #: ``max_concurrent + _max_total_abandoned``.
        self._payload_in_flight = 0
        self._payload_start_lock = threading.Lock()
        self._max_total_abandoned = max(1, int(self.max_concurrent))
        #: Detail of the most recent guarded-run timeout (stuck call
        #: + outstanding abandoned count), for the failure alert's
        #: reason line.  Set only by _run_payload_guarded on a
        #: timeout; _execute reads it right after the call.
        self._last_guard_timeout: dict[str, Any] | None = None
        #: Classification of the most recent guarded-run failure
        #: (``{"retryable": bool, "category": str}``), for the
        #: classified retry in _execute. Set only by
        #: _run_payload_guarded on a failure; _execute reads it right
        #: after the call. A declared failure is never retryable; a
        #: timeout always is.
        self._last_run_failure: dict[str, Any] | None = None
        #: job id -> consecutive deferrals under resource pressure.
        self._deferrals: dict[str, int] = {}
        #: jitter source for backoff (seedable in tests).
        self._rng = random.Random()
        #: health bookkeeping — the numbers behind ``/schedule health``
        self._started_at: float | None = None
        self._last_tick_at: float | None = None
        self._last_redeliver_at = 0.0
        self._tick_errors = 0

    def _ensure_blackout_column(self) -> None:
        """Lazily add ``schedule_jobs.blackout_dates`` on older databases.

        The column postdates migrations 15/81/85; rather than touching the
        shared migrations module (another section's file), the scheduler
        ensures its own column at construction.  Idempotent and
        best-effort: a failure here must never stop the scheduler.
        """
        if self.db is None:
            return
        try:
            self.db.execute(
                "ALTER TABLE schedule_jobs ADD COLUMN blackout_dates "
                "TEXT NOT NULL DEFAULT ''")
        except Exception as exc:  # noqa: BLE001
            if "duplicate column" not in str(exc).lower():
                _log.debug("scheduler blackout column ensure failed: %s", exc)

    def _ensure_run_status_column(self) -> None:
        """Lazily add ``schedule_runs.status`` on older databases (AA-67).

        The run journal's ``ok`` bit alone cannot say "never ran":
        skipped and missed firings were recorded ok=True, so every
        history view read them as successes.  ``status`` carries the
        firing's true state (ran / failed / skipped — written by
        :meth:`_record_run` from now on; legacy rows keep '' and
        readers derive ran/failed from the ok bit).  Same discipline
        as the blackout column: the shared migrations module is not
        touched; the scheduler ensures its own column, idempotently
        and best-effort.
        """
        if self.db is None:
            return
        try:
            self.db.execute(
                "ALTER TABLE schedule_runs ADD COLUMN status "
                "TEXT NOT NULL DEFAULT ''")
        except Exception as exc:  # noqa: BLE001
            if "duplicate column" not in str(exc).lower():
                _log.debug("scheduler run-status column ensure failed: "
                           "%s", exc)

    def _ensure_routine_column(self) -> None:
        """Lazily add ``schedule_jobs.routine`` and backfill it ONCE.

        Pass #71: routine (quiet bookkeeping) classification used to be
        a substring match on the job's name, computed at run time.  It
        is now a first-class field.  Rows persisted before the field
        existed load with the sentinel ``-1`` and are backfilled here —
        exactly once, at first construction on the database — with the
        value the legacy name rule computed for them, so every existing
        job keeps its day-one classification.  New rows always carry an
        explicit 0/1 from :meth:`add`, so the sentinel only ever
        appears on pre-flag rows.  Idempotent and best-effort, like
        the blackout column: a failure here must never stop the
        scheduler (an unbackfilled row reads as non-routine until the
        next construction retries).
        """
        if self.db is None:
            return
        try:
            self.db.execute(
                "ALTER TABLE schedule_jobs ADD COLUMN routine "
                "INTEGER NOT NULL DEFAULT -1")
        except Exception as exc:  # noqa: BLE001
            if "duplicate column" not in str(exc).lower():
                _log.debug("scheduler routine column ensure failed: %s",
                           exc)
                return
        try:
            stale = self.db.query(
                "SELECT id, name FROM schedule_jobs WHERE routine < 0")
        except Exception as exc:  # noqa: BLE001
            record_failure("scheduler.routine_column_select", exc)
            return
        for row in stale or []:
            try:
                with self.db.transaction():
                    self.db.execute(
                        "UPDATE schedule_jobs SET routine = ? WHERE id = ?",
                        (1 if _legacy_routine_from_name(row.get("name"))
                         else 0, row.get("id")))
            except Exception:  # noqa: BLE001
                _log.debug("scheduler routine backfill failed for %s",
                           row.get("id"), exc_info=True)

    def _ensure_claim_column(self) -> None:
        """Lazily add ``schedule_jobs.firing_claim`` (H-25 atomic claim).

        Same discipline as the other _ensure_* columns: idempotent,
        best-effort, never stops the scheduler.
        """
        if self.db is None:
            return
        try:
            self.db.execute(
                "ALTER TABLE schedule_jobs ADD COLUMN firing_claim "
                "TEXT NOT NULL DEFAULT ''")
        except Exception as exc:  # noqa: BLE001
            if "duplicate column" not in str(exc).lower():
                _log.debug("scheduler firing-claim column ensure failed: %s", exc)

    # ── minimal grants (CR-9) ────────────────────────────────────────────
    def grant_for_tool(self, tool: str) -> CapabilitySet:
        """The grant a scheduled call of ``tool`` runs with.

        ``"minimal"`` (default): exactly the tool's declared
        capability, looked up live in the registry — a named, minimal
        grant, never ``all()``. Unknown / capability-less / ``"owner"``
        tools get ``CapabilitySet.none()`` (deny-closed). ``"all"``:
        the legacy full grant, only when explicitly configured.
        NOTE: a capability-less tool is ungated inside the registry
        itself (``registry.py`` checks only ``if spec.capability``) —
        the grant cannot gate what the registry never checks; that
        registry change is listed in the worker report.
        """
        if self.tool_grant_mode == "all":
            _log.warning("scheduler: tool %r runs with CapabilitySet.all() "
                         "(tool_grant_mode='all' — explicit opt-in)", tool)
            return CapabilitySet.all()
        tools = getattr(self.context, "tools", None)
        spec = None
        if tools is not None:
            getter = getattr(tools, "get", None)
            if callable(getter):
                try:
                    spec = getter(tool)
                except Exception:  # noqa: BLE001 - lookup failure is deny-closed
                    spec = None
        cap = str(getattr(spec, "capability", "") or "").strip() if spec is not None else ""
        if cap and cap in Capability.ALL:
            return CapabilitySet.of(cap)
        return CapabilitySet.none()

    def grant_for_command(self) -> CapabilitySet:
        """Grant for a scheduled shell command (via the ``shell_run`` tool)."""
        grant = self.grant_for_tool("shell_run")
        if grant == CapabilitySet.none() and self.tool_grant_mode == "minimal":
            # shell_run unregistered in this registry (test doubles):
            # fall back to its declared capability name, not all().
            return CapabilitySet.of(Capability.EXEC_SHELL)
        return grant

    def routine_authority(self, job_name: str, tool: str,
                          payload: dict[str, Any], *,
                          routine: bool = False,
                          args: dict[str, Any] | None = None,
                          ) -> dict[str, Any]:
        """Routine/system-actor authority kwargs for one firing.

        Eligible when the job row is routine, the tool is an internal
        ``__*_tick__``, or the payload declares ``routine_mode``. The
        payload may override per job: ``routine_mode`` (scoped |
        allowlist | token | confirm | unlimited), ``routine_path_scope``
        (list of prefixes), ``routine_ttl_s`` / ``routine_max_uses``
        (absent/None = unlimited). Returns kwargs for ``tools.call``:
        a named scheduler actor, the per-job scoped RoutineGrant, and
        in token mode the policy-issued job token. A registry without
        routine support (test doubles) gets just the actor.
        """
        eligible = bool(
            routine
            or (tool.startswith("__") and tool.endswith("__"))
            or payload.get("routine_mode"))
        actor = f"scheduler:{job_name}" if job_name else "scheduler"
        if not eligible:
            return {"actor": actor}
        tools = getattr(self.context, "tools", None)
        builder = getattr(tools, "routine_grant_for", None)
        if not callable(builder):
            return {"actor": actor}
        scope = payload.get("routine_path_scope") or ()
        if isinstance(scope, str):
            scope = (scope,)
        grant, token, mode = builder(
            job_name or tool, tool, args=args or {},
            mode=payload.get("routine_mode") or None,
            path_scope=tuple(scope),
            ttl_s=payload.get("routine_ttl_s"),
            max_uses=payload.get("routine_max_uses"))
        out: dict[str, Any] = {"actor": actor, "routine_grant": grant,
                               "routine_mode": mode}
        if token:
            out["confirmation"] = token
        return out

    # ── atomic firing claim (H-25) ───────────────────────────────────────
    def _claim_job(self, job_id: str, *, now: float | None = None) -> str | None:
        """Atomically claim ``job_id`` for this tick's firing.

        ``UPDATE ... WHERE firing_claim IS NULL OR '' OR stale`` — two
        processes (CLI + bot, two bot workers) cannot both claim the
        same firing. Returns the claim token, or None when another
        (live) driver holds the claim. A claim whose timestamp is
        older than ``FIRING_CLAIM_STALE_AFTER_S`` is stolen. Returns
        the token also when the DB cannot report rowcount (test
        doubles) — the claim is then best-effort, never a crash.
        """
        if self.db is None:
            return new_id("claim")
        token = new_id("claim")
        at = now if now is not None else time.time()
        claim = f"{token}:{at:.3f}"
        try:
            cur = self.db.execute(
                "UPDATE schedule_jobs SET firing_claim = ? WHERE id = ? "
                "AND (firing_claim IS NULL OR firing_claim = '' OR "
                "CAST(substr(firing_claim, instr(firing_claim, ':') + 1) "
                "AS REAL) < ?)",
                (claim, job_id, at - FIRING_CLAIM_STALE_AFTER_S))
        except Exception as exc:  # noqa: BLE001 - claim is best-effort on odd DBs
            _log.debug("scheduler claim failed for %s: %s", job_id, exc)
            return token
        try:
            rowcount = int(getattr(cur, "rowcount", 1))
        except (TypeError, ValueError):
            return token
        if rowcount == 1:
            return token
        if rowcount == 0:
            return None
        return token

    def _release_claim(self, job_id: str, token: str | None) -> None:
        """Release a firing claim — only if it is still ours."""
        if self.db is None or not token:
            return
        try:
            self.db.execute(
                "UPDATE schedule_jobs SET firing_claim = '' WHERE id = ? "
                "AND firing_claim LIKE ?",
                (job_id, f"{token}:%"))
        except Exception as exc:  # noqa: BLE001 - release is best-effort; stale claims expire
            _log.debug("scheduler claim release failed for %s: %s", job_id, exc)

    @staticmethod
    def _classify_tick_error(exc: BaseException) -> str:
        """``"transient"`` or ``"fatal"`` for a tick-level error (H-25).

        Transient (re-queue: the due jobs stay due and fire next
        tick): DB lock / busy / timeout, connection resets. Anything
        else is fatal for this tick (alert, do not silently skip).
        """
        text = f"{type(exc).__name__}: {exc}".lower()
        for marker in ("locked", "busy", "timeout", "timed out",
                       "connection reset", "connection refused",
                       "temporarily unavailable", "database is locked"):
            if marker in text:
                return "transient"
        return "fatal"

    def _note_tick_query_failure(self, exc: BaseException) -> None:
        """Record a tick-query failure, re-queue + alert (H-25).

        The due rows were never read, so nothing was dropped — the
        jobs stay due and the next tick retries them. After 3
        consecutive failures the owner is alerted once (until a clean
        tick resets the streak).
        """
        self._tick_errors += 1
        self._tick_query_failures += 1
        kind = self._classify_tick_error(exc)
        record_failure("scheduler.tick_query", exc)
        _log.error("scheduler tick query failed (%s, streak %d): %s",
                   kind, self._tick_query_failures, exc)
        if self._tick_query_failures >= 3 and not self._tick_query_alerted:
            self._tick_query_alerted = True
            try:
                self.notifier.publish(
                    "schedule", "❌ scheduler tick failing",
                    f"the due-job query has failed "
                    f"{self._tick_query_failures} ticks in a row "
                    f"({kind}): {exc}. Due jobs are still queued and "
                    "will be retried — nothing was dropped.",
                    output_kind="scheduled")
            except Exception:  # noqa: BLE001 - alerting never breaks the tick
                _log.debug("scheduler tick-failure alert failed", exc_info=True)

    def _tick_mission_watchdog(self) -> None:
        """Run health() + self_heal() on stuck missions (H-25)."""
        runner = getattr(self, "mission_runner", None)
        if runner is None:
            return
        try:
            health = runner.health()
        except Exception as exc:  # noqa: BLE001 - watchdog never breaks the tick
            record_failure("scheduler.mission_health", exc)
            return
        for mission_id in (health or {}).get("stuck") or []:
            try:
                runner.self_heal(mission_id, background=True)
            except Exception as exc:  # noqa: BLE001 - one heal never breaks the tick
                record_failure("scheduler.mission_self_heal", exc)

    # ── cross-system wiring (bus + ledger; both fail-open) ────────────────

    def _emit_bus(self, topic: str, data: dict[str, Any]) -> None:
        """Publish a scheduler event.  Telemetry/control for other
        systems — a broken bus or subscriber must never break a job."""
        try:
            global_bus.publish(Event(topic=topic, data=data,
                                     source="nomorals.agents.scheduler"))
        except Exception:  # noqa: BLE001
            _log.debug("scheduler bus publish %s failed", topic,
                       exc_info=True)

    def _ledger(self, kind: str, ref_id: str, summary: str, *,
                cost_seconds: float = 0.0, cost_tokens: int = 0,
                ok: bool = True, learned: str = "",
                metadata: dict[str, Any] | None = None) -> str:
        """Journal one entry to the unified autonomy ledger. Never raises."""
        try:
            return record_ledger(self.db, "scheduler", kind, ref_id,
                                 summary, cost_seconds=cost_seconds,
                                 cost_tokens=cost_tokens, ok=ok,
                                 learned=learned, metadata=metadata)
        except Exception:  # noqa: BLE001
            _log.debug("scheduler ledger write failed", exc_info=True)
            return ""

    # ── resource pressure ────────────────────────────────────────────────

    def _pressure_gate(self) -> tuple[bool, list[str]]:
        """Consult the injected resource advisor once per tick.

        Returns ``(defer_heavy, reasons)``.  Heavy jobs defer when the
        advisory reports ``throttled`` or ``ok == False``.  Never raises
        and never blocks: with no advisor there is no gating, and a
        failing advisor fails closed for heavy work while light jobs
        still run.
        """
        advisor = self._resources
        if advisor is None:
            return False, []
        try:
            advisory = advisor.consult()
        except Exception as exc:  # noqa: BLE001
            _log.warning("scheduler resource consult failed (%s); "
                         "deferring heavy jobs this tick", exc)
            return True, [f"consult failed: {exc}"]
        if not isinstance(advisory, dict):
            return True, ["consult returned non-dict advisory"]
        throttled = bool(advisory.get("throttled", False))
        ok = bool(advisory.get("ok", True))
        reasons = [str(r) for r in (advisory.get("reasons") or [])]
        if throttled or not ok:
            return True, reasons
        return False, reasons

    @staticmethod
    def _is_routine(row: dict[str, Any]) -> bool:
        """True when the job row carries the first-class routine flag.

        Routine = quiet bookkeeping class: a successful run does not
        page the owner.  The flag is data (Pass #71) — set explicitly
        at registration, backfilled once for pre-flag rows — and is
        NEVER derived from the job's name at run time.  An unset
        sentinel (``-1``, a pre-flag row this process has not
        backfilled) reads as non-routine: silence is opt-in.
        """
        try:
            return int(row.get("routine") or 0) == 1
        except (TypeError, ValueError):
            return False

    @staticmethod
    def _is_heavy(row: dict[str, Any]) -> bool:
        """True when the job row marks heavy work.

        Explicit ``heavy`` wins; otherwise a numeric ``weight`` at or
        above :data:`HEAVY_WEIGHT_THRESHOLD` counts as heavy.  The
        default (neither set) is light.
        """
        try:
            if int(row.get("heavy") or 0):
                return True
        except (TypeError, ValueError) as exc:
            record_failure("scheduler.is_heavy_flag", exc)
        try:
            weight = float(row.get("weight") or 0.0)
        except (TypeError, ValueError):
            return False
        return weight >= HEAVY_WEIGHT_THRESHOLD

    # ── CRUD ─────────────────────────────────────────────────────────────────
    def add(
        self,
        name: str,
        spec: str,
        payload_kind: str,
        payload: dict[str, Any],
        *,
        timezone: str = "",
        depends_on: str | list[str] = "",
        depends_policy: str = "all_ok",
        max_retries: int = 0,
        retry_delay: float = 60.0,
        backoff: str = "exponential",
        backoff_max_s: float = 3600.0,
        backoff_jitter: float = 0.25,
        missed_fire_policy: str = "fire_now",
        overlap_policy: str = "concurrent",
        run_timeout_s: float = 0.0,
        heavy: bool = False,
        weight: float = 0.0,
        blackout_dates: list[str] | str | None = None,
        start_jitter_s: float = 0.0,
        routine: bool | None = None,
        detached: bool = False,
        progress_unit: str = "",
        progress_total: float = 0.0,
    ) -> dict[str, Any]:
        if self.db is None:
            raise RuntimeError("scheduler needs a database context")
        kind, detail = parse_schedule_spec(spec)
        if payload_kind not in {"message", "tool", "command"}:
            raise ValueError("payload_kind must be message, tool, or command")
        if payload_kind == "message" and not str(payload.get("text") or "").strip():
            raise ValueError("message payloads need a 'text'")
        if payload_kind == "tool" and not str(payload.get("tool") or "").strip():
            raise ValueError("tool payloads need a 'tool' name")
        if payload_kind == "command" and not str(payload.get("command") or "").strip():
            raise ValueError("command payloads need a 'command'")
        # dependency: one id or a list; every named job must exist
        dep_ids = _parse_depends(depends_on)
        canonical_deps: list[str] = []
        for dep in dep_ids:
            row = self._find(dep)
            if row is None:
                raise ValueError(f"depends_on: no job {dep!r}")
            canonical_deps.append(row["id"])  # canonicalize to the full id
        depends_policy = (depends_policy or "all_ok").strip().lower()
        if depends_policy not in DEPENDS_POLICIES:
            raise ValueError(
                f"depends_policy must be one of {sorted(DEPENDS_POLICIES)}, "
                f"got {depends_policy!r}")
        max_retries = max(0, int(max_retries))
        retry_delay = max(10.0, float(retry_delay))
        backoff = (backoff or "exponential").strip().lower()
        if backoff not in BACKOFF_STRATEGIES:
            raise ValueError(
                f"backoff must be one of {sorted(BACKOFF_STRATEGIES)}, "
                f"got {backoff!r}")
        backoff_max_s = max(60.0, float(backoff_max_s or 3600.0))
        backoff_jitter = min(0.9, max(0.0, float(backoff_jitter or 0.0)))
        missed_fire_policy = (missed_fire_policy or "fire_now").strip().lower()
        if missed_fire_policy not in MISSED_FIRE_POLICIES:
            raise ValueError(
                f"missed_fire_policy must be one of "
                f"{sorted(MISSED_FIRE_POLICIES)}, got {missed_fire_policy!r}")
        overlap_policy = (overlap_policy or "concurrent").strip().lower()
        if overlap_policy not in OVERLAP_POLICIES:
            raise ValueError(
                f"overlap_policy must be one of {sorted(OVERLAP_POLICIES)}, "
                f"got {overlap_policy!r}")
        run_timeout_s = max(0.0, float(run_timeout_s or 0.0))
        # routine: None means "not specified" and lands on the
        # conservative default False — a job's successes page the owner
        # unless its registrar explicitly marks it quiet bookkeeping.
        # (Pre-flag persisted rows never pass through here; they are
        # backfilled with their legacy classification at construction.)
        routine_flag = bool(routine) if routine is not None else False
        blackout = _parse_blackout_dates(blackout_dates)
        start_jitter_s = max(0.0, float(start_jitter_s or 0.0))
        # explicit timezone arg wins; daily spec may also embed one
        timezone = (timezone or "").strip()
        if timezone:
            try:
                ZoneInfo(timezone)
            except ZoneInfoNotFoundError:
                raise ValueError(f"unknown timezone: {timezone!r}")
        elif kind == "daily":
            # spec like "daily 22:00 America/New_York" embeds the tz in detail
            _, embedded_tz = _split_daily_detail(str(detail))
            timezone = embedded_tz
        now = time.time()
        if kind == "at" and detail <= now:
            raise ValueError("one-shot time is in the past")
        next_run = self._initial_next_run(kind, detail, now, timezone)
        if next_run is None:
            raise ValueError("schedule yields no future occurrences")
        if start_jitter_s > 0 and kind != "at":
            # systemd RandomizedDelaySec: spread the first firing so jobs
            # created together don't thundering-herd the first tick.
            next_run += self._rng.uniform(0, start_jitter_s)
        job_id = new_id()
        # store the detail; for daily keep "HH:MM [tz]" so the tz survives
        if kind == "every":
            spec_str = str(int(detail))
        elif kind == "daily" and timezone and " " not in str(detail):
            spec_str = f"{detail} {timezone}"
        else:
            spec_str = str(detail)
        # Idempotency guard: an exact replay — same name, kind, spec,
        # payload and timezone as an enabled job already in the table —
        # returns that job instead of inserting a duplicate.  The
        # ensure_* registrars promise "idempotent by name", but their
        # existence check is a separate query: when it fails (or two
        # contexts share one db) an unconditional insert used to mint a
        # second copy of the very same job.  Distinct jobs that merely
        # share a name (different spec or payload) are untouched.
        job_name = (name or "").strip() or "job"
        existing = self.db.query_one(
            "SELECT * FROM schedule_jobs WHERE name = ? AND kind = ? "
            "AND spec = ? AND payload_kind = ? AND payload = ? "
            "AND timezone = ? AND enabled = 1",
            (job_name, kind, spec_str, payload_kind, json.dumps(payload),
             timezone))
        if existing:
            return {"id": existing["id"], "name": job_name, "kind": kind,
                    "next_run": existing["next_run"], "deduped": True}
        with self.db.transaction():
            self.db.execute(
                "INSERT INTO schedule_jobs (id, name, kind, spec, payload_kind, payload, "
                "enabled, next_run, last_run, last_result, created_at, updated_at, "
                "timezone, depends_on, depends_policy, max_retries, retry_delay, "
                "retry_count, backoff, backoff_max_s, backoff_jitter, "
                "missed_fire_policy, overlap_policy, run_timeout_s, heavy, weight, "
                "blackout_dates, routine, detached, progress_unit, progress_total) "
                "VALUES (?, ?, ?, ?, ?, ?, 1, ?, NULL, '', ?, ?, ?, ?, ?, ?, ?, "
                "0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    job_id, (name or "").strip() or "job", kind,
                    spec_str,
                    payload_kind, json.dumps(payload),
                    next_run, now, now,
                    timezone, json.dumps(canonical_deps), depends_policy,
                    max_retries, retry_delay,
                    backoff, backoff_max_s, backoff_jitter,
                    missed_fire_policy, overlap_policy, run_timeout_s,
                    1 if heavy else 0, float(weight or 0.0),
                    json.dumps(blackout),
                    1 if routine_flag else 0,
                    1 if detached else 0,
                    str(progress_unit or "").strip(),
                    max(0.0, float(progress_total or 0.0)),
                ),
            )
        self._ledger("schedule", job_id,
                     f"scheduled {name!r} ({kind} {spec_str})",
                     metadata={"kind": kind, "spec": spec_str,
                               "payload_kind": payload_kind})
        return {"id": job_id, "name": (name or "").strip() or "job", "kind": kind,
                "next_run": next_run}

    def list_jobs(self, *, include_disabled: bool = True) -> list[dict[str, Any]]:
        if self.db is None:
            return []
        try:
            rows = self.db.query(
                "SELECT * FROM schedule_jobs ORDER BY COALESCE(next_run, 0) ASC"
            )
        except Exception as exc:  # noqa: BLE001
            record_failure("scheduler.list_jobs", exc)
            return []
        jobs = []
        for row in rows:
            if not include_disabled and not row.get("enabled"):
                continue
            jobs.append(self._format_job(row))
        return jobs

    def remove(self, ref: str) -> bool:
        row = self._find(ref)
        if not row:
            return False
        with self.db.transaction():
            self.db.execute("DELETE FROM schedule_jobs WHERE id = ?", (row["id"],))
        return True

    def set_interval(self, ref: str, seconds: float) -> dict[str, Any] | None:
        """Reschedule a recurring (``every``) job with a new interval.

        Used by the cost-aware cognitive cadence (wave 63) to tighten or
        relax the heartbeat live, without a restart.  One-shot (``at``)
        and daily jobs are left alone (returns None).  ``seconds`` is
        clamped like everything else the scheduler runs.
        """
        row = self._find(ref)
        if row is None or row.get("kind") != "every":
            return None
        seconds = min(48 * 3600.0, max(10.0, float(seconds)))
        now = time.time()
        with self.db.transaction():
            self.db.execute(
                "UPDATE schedule_jobs SET spec=?, next_run=?, updated_at=? "
                "WHERE id=?",
                (str(int(seconds)), now + seconds, now, row["id"]))
        return self._find(ref)

    def set_enabled(self, ref: str, enabled: bool) -> dict[str, Any]:
        row = self._find(ref)
        if not row:
            raise LookupError(f"no job {ref!r}")
        with self.db.transaction():
            self.db.execute(
                "UPDATE schedule_jobs SET enabled = ?, updated_at = ? WHERE id = ?",
                (1 if enabled else 0, time.time(), row["id"]),
            )
        return self._format_job(self._find(ref))

    def set_routine(self, ref: str, routine: bool) -> dict[str, Any]:
        """Set or clear a job's first-class ``routine`` flag (Pass #84).

        Mirrors :meth:`set_enabled`: the stored row is the whole story,
        so the toggle takes effect on the NEXT run's alerting — the
        runner reads the flag from the row it is executing, never from
        a cache — with no restart semantics.
        """
        row = self._find(ref)
        if not row:
            raise LookupError(f"no job {ref!r}")
        with self.db.transaction():
            self.db.execute(
                "UPDATE schedule_jobs SET routine = ?, updated_at = ? "
                "WHERE id = ?",
                (1 if routine else 0, time.time(), row["id"]),
            )
        return self._format_job(self._find(ref))

    def set_overlap_policy(self, ref: str, policy: str) -> dict[str, Any]:
        """Set a job's overlap policy (2026-11-19 stall).

        Mirrors :meth:`set_routine`: the stored row is the whole story,
        so the new policy takes effect on the NEXT tick's overlap gate
        with no restart.  Registrars call this to reconcile a persisted
        row with the policy the code now declares — ``add()`` only ever
        sets the policy on a fresh row, so without it a job registered
        months ago keeps the policy it was born with forever (the news
        poll kept ``concurrent`` and stacked a second ghost behind the
        first, 1 → 2 abandoned workers).
        """
        policy = (policy or "concurrent").strip().lower()
        if policy not in OVERLAP_POLICIES:
            raise ValueError(
                f"overlap_policy must be one of {sorted(OVERLAP_POLICIES)}, "
                f"got {policy!r}")
        row = self._find(ref)
        if not row:
            raise LookupError(f"no job {ref!r}")
        with self.db.transaction():
            self.db.execute(
                "UPDATE schedule_jobs SET overlap_policy = ?, "
                "updated_at = ? WHERE id = ?",
                (policy, time.time(), row["id"]),
            )
        return self._format_job(self._find(ref))

    def set_blackout_dates(self, ref: str,
                           dates: list[str] | str | None) -> dict[str, Any]:
        """Replace a job's exclusion-calendar blackout dates.

        ``dates`` is a list of ``YYYY-MM-DD`` (or comma-separated string);
        empty/None clears the calendar.  Invalid dates raise ValueError.
        """
        row = self._find(ref)
        if not row:
            raise LookupError(f"no job {ref!r}")
        blackout = _parse_blackout_dates(dates)
        with self.db.transaction():
            self.db.execute(
                "UPDATE schedule_jobs SET blackout_dates = ?, updated_at = ? "
                "WHERE id = ?",
                (json.dumps(blackout), time.time(), row["id"]),
            )
        return self._format_job(self._find(ref))

    def _find(self, ref: str) -> dict[str, Any] | None:
        """Resolve a job by id, name, or id prefix — never guesses.

        Exact id wins, then exact name, then a unique id prefix.  A prefix
        matching two or more jobs raises :class:`AmbiguousRef` instead of
        silently acting on the first row.
        """
        if self.db is None:
            return None
        ref = (ref or "").strip()
        if not ref:
            return None
        row = self.db.query_one("SELECT * FROM schedule_jobs WHERE id = ?", (ref,))
        if row:
            return row
        row = self.db.query_one("SELECT * FROM schedule_jobs WHERE name = ?", (ref,))
        if row:
            return row
        rows = self.db.query(
            "SELECT * FROM schedule_jobs WHERE id LIKE ? ESCAPE '\\' "
            "ORDER BY created_at DESC",
            (_like_escape(ref) + "%",),
        )
        if not rows:
            return None
        res = resolve_id_prefix(ref, [r["id"] for r in rows])
        if res.outcome == "ambiguous":
            by_id = {r["id"]: r for r in rows}
            raise AmbiguousRef(
                ref,
                [(c, by_id[c].get("name") or c) for c in res.matches],
                min_unique_prefix_len([r["id"] for r in rows]),
                entity="scheduled job",
            )
        if res.outcome in ("exact", "unique"):
            want = res.matches[0]
            for r in rows:
                if r["id"] == want:
                    return r
        return None

    # ── scheduling math ──────────────────────────────────────────────────────
    def _initial_next_run(self, kind: str, detail: Any, now: float,
                          timezone: str = "") -> float | None:
        if kind == "at":
            return float(detail)
        if kind == "every":
            return now + float(detail)
        if kind == "cron":
            return _next_cron(str(detail), datetime.fromtimestamp(now), timezone)
        if kind == "rrule":
            return _rrule_next(str(detail), now, now, timezone)
        return _next_daily(str(detail), datetime.fromtimestamp(now), timezone)

    def _next_after_run(self, row: dict[str, Any], now: float) -> tuple[float | None, bool]:
        """(next_run, still_enabled) after a job fires."""
        kind = row["kind"]
        tz = str(row.get("timezone") or "")
        if kind == "at":
            return None, False
        if kind == "every":
            return now + float(row["spec"]), True
        if kind == "cron":
            return _next_cron(str(row["spec"]), datetime.fromtimestamp(now), tz), True
        if kind == "rrule":
            nxt = _rrule_next(str(row["spec"]),
                              float(row.get("created_at") or now), now, tz)
            # an exhausted RRULE (COUNT/UNTIL) retires the job like a
            # one-shot — it stays in the table, disabled, for the record.
            return (nxt, True) if nxt is not None else (None, False)
        return _next_daily(str(row["spec"]), datetime.fromtimestamp(now), tz), True

    def _dependency_ok(self, row: dict[str, Any]) -> bool:
        """True when the job's ``depends_on`` gate is open.

        ``depends_on`` is a list of job ids (a lone id is one entry).
        ``depends_policy`` decides the gate:

        * ``all_ok`` — every dependency's last run succeeded;
        * ``any_ok`` — at least one dependency's last run succeeded;
        * ``latest_ok`` — the most recently-run dependency succeeded.

        A deleted dependency, or one that never ran, keeps the gate shut —
        the job waits instead of silently running.
        """
        dep_ids = _parse_depends(row.get("depends_on"))
        if not dep_ids:
            return True
        if self.db is None:
            return False
        policy = str(row.get("depends_policy") or "all_ok").strip().lower()
        if policy not in DEPENDS_POLICIES:
            policy = "all_ok"
        results: list[tuple[bool, float]] = []  # (succeeded, last_run)
        for dep_id in dep_ids:
            dep = self.db.query_one(
                "SELECT last_result, last_run FROM schedule_jobs WHERE id = ?",
                (dep_id,))
            if not dep:
                # dependency was deleted — treat as unmet, don't silently run
                return False
            last = str(dep.get("last_result") or "")
            # never ran counts as unmet; only an explicit success opens the gate
            succeeded = bool(last) and not last.startswith("job failed")
            try:
                last_run = float(dep.get("last_run") or 0.0)
            except (TypeError, ValueError):
                last_run = 0.0
            results.append((succeeded, last_run))
        if policy == "any_ok":
            return any(ok for ok, _ in results)
        if policy == "latest_ok":
            # the most recently executed dependency decides
            latest = max(results, key=lambda r: r[1])
            return bool(latest[0]) and latest[1] > 0
        return all(ok for ok, _ in results)  # all_ok

    # ── missed-fire policies ───────────────────────────────────────────────

    def _apply_missed_fire(
        self,
        row: dict[str, Any],
        now: float,
        *,
        cutoff: float | None = None,
        trigger_source: str = "tick",
    ) -> dict[str, Any] | None:
        """Apply the job's ``missed_fire_policy`` to a stale ``next_run``.

        Returns the execution outcome when the policy fired the job
        (``fire_now``), else None (the schedule was advanced without
        running).  ``cutoff`` (used by catch-up) degrades ``fire_now`` to
        ``skip`` for firings older than the bound — a job missed by days
        is stale, not merely late.
        """
        job_id = row["id"]
        next_run = float(row.get("next_run") or now)
        lateness = now - next_run
        if self._is_blackout_day(row, now):
            self._skip_blackout(row, now)
            return None
        policy = str(row.get("missed_fire_policy") or "fire_now").strip().lower()
        if policy not in MISSED_FIRE_POLICIES:
            policy = "fire_now"
        too_stale = cutoff is not None and next_run < cutoff
        if policy == "fire_now" and not too_stale:
            # Ghost gate (2026-12-04): this path calls _execute
            # directly and never passes the tick's overlap check — a
            # stale next_run would fire a second worker beside a live
            # ghost. Defer instead; the re-check fires soon after the
            # ghost dies.
            if self.abandoned_count(job_id) > 0:
                self._defer_ghost(row, now,
                                  trigger_source=trigger_source)
                return None
            # coalesce: one run now, no matter how many periods were missed
            _log.info("scheduler: job %s (%s) missed its firing by %ds — "
                      "firing now (missed_fire_policy=fire_now)",
                      job_id, row.get("name"), int(lateness))
            return self._execute(row, trigger_source=trigger_source)
        # skip / next_only / stale fire_now: advance without executing
        self._advance_past_missed(row, now, policy)
        reason = (f"skipped: firing missed by {int(lateness)}s "
                  f"(missed_fire_policy={policy}"
                  f"{', too stale to fire' if too_stale else ''})")
        self._record_run(job_id, now, 0.0, False, reason, 0,
                         trigger_source, status="skipped")
        self._ledger("skipped", job_id,
                     f"{row.get('name')}: {reason}",
                     metadata={"policy": policy, "lateness_s": int(lateness)})
        _log.info("scheduler: job %s (%s) %s", job_id, row.get("name"), reason)
        return None

    def _advance_past_missed(self, row: dict[str, Any], now: float,
                             policy: str) -> None:
        """Move the schedule past a missed firing without executing.

        Both ``skip`` and ``next_only`` land the next firing on the
        schedule's own clock — the first firing strictly after ``now``
        on the grid the missed firing sat on — so a miss never shifts
        the phase.  An ``every`` job steps forward from the missed
        firing by its interval; a ``cron`` / ``daily`` / ``rrule`` job
        takes its next wall-clock occurrence after ``now`` (those
        grids are absolute, so "after now" IS on the clock).  The old
        ``skip`` rescheduled from ``now`` (``now + interval`` for
        ``every``), which moved the phase to the late moment — a
        30-minute job missed by 40 minutes came back 40 minutes off
        its grid, and every later firing inherited the shift.  One-shot
        jobs simply disable — a missed one-shot never fires late.
        """
        kind = row["kind"]
        if kind == "at":
            next_run: float | None = None
            still_enabled = False
        elif kind == "every":
            interval = max(10.0, float(row["spec"] or 10.0))
            missed = float(row.get("next_run") or now)
            # First grid point strictly after now, anchored at the
            # missed firing — arithmetic, not a loop: a job missed by
            # days with a 10s floor must not iterate period by period.
            steps = math.ceil((now - missed) / interval)
            next_run = missed + max(1, steps) * interval
            if next_run <= now:
                next_run += interval
            still_enabled = True
        elif kind == "cron":
            tz = str(row.get("timezone") or "")
            next_run = _next_cron(str(row["spec"]),
                                  datetime.fromtimestamp(now), tz)
            still_enabled = True
        elif kind == "rrule":
            tz = str(row.get("timezone") or "")
            nxt = _rrule_next(str(row["spec"]),
                              float(row.get("created_at") or now), now, tz)
            next_run, still_enabled = ((nxt, True) if nxt is not None
                                       else (None, False))
        else:  # daily
            tz = str(row.get("timezone") or "")
            next_run = _next_daily(str(row["spec"]),
                                   datetime.fromtimestamp(now), tz)
            still_enabled = True
        with self.db.transaction():
            self.db.execute(
                "UPDATE schedule_jobs SET next_run = ?, enabled = ?, "
                "retry_count = 0, updated_at = ? WHERE id = ?",
                (next_run, 1 if still_enabled else 0, time.time(), row["id"]),
            )

    def _is_blackout_day(self, row: dict[str, Any], now: float) -> bool:
        """True when ``now`` falls on one of the job's blackout dates.

        Evaluated in the job's timezone (Quartz exclusion-calendar
        semantics): a due firing on a blackout day is skipped without
        running — the schedule advances, the skip is journaled.
        """
        try:
            dates = json.loads(row.get("blackout_dates") or "[]")
        except (ValueError, TypeError):
            return False
        if not dates:
            return False
        tz_name = str(row.get("timezone") or "").strip()
        try:
            tz = ZoneInfo(tz_name) if tz_name else None
        except ZoneInfoNotFoundError:
            tz = None
        today = datetime.fromtimestamp(now, tz=tz).strftime("%Y-%m-%d")
        return today in {str(d) for d in dates}

    def _skip_blackout(self, row: dict[str, Any], now: float) -> None:
        """Advance past a blackout-day firing without executing."""
        job_id = row["id"]
        next_run, still_enabled = self._next_after_run(row, now)
        with self.db.transaction():
            self.db.execute(
                "UPDATE schedule_jobs SET next_run = ?, enabled = ?, "
                "retry_count = 0, updated_at = ? WHERE id = ?",
                (next_run, 1 if still_enabled else 0, time.time(), job_id),
            )
        reason = "skipped: blackout date (exclusion calendar)"
        self._record_run(job_id, now, 0.0, False, reason, 0, "tick",
                         status="skipped")
        self._ledger("skipped", job_id, f"{row.get('name')}: {reason}")
        _log.info("scheduler: job %s (%s) %s", job_id, row.get("name"), reason)

    def catch_up_on_startup(self, *, max_age_hours: float = 24.0) -> list[dict[str, Any]]:
        """Run jobs whose ``next_run`` passed while the bot was down.

        Each missed job's own ``missed_fire_policy`` decides what happens
        (``fire_now`` / ``skip`` / ``next_only``); ``max_age_hours`` is the
        staleness bound beyond which even ``fire_now`` degrades to
        ``skip``.  Returns the outcomes of the jobs that actually fired.
        """
        if self.db is None:
            return []
        now = time.time()
        cutoff = now - max(0.0, float(max_age_hours)) * 3600
        try:
            rows = self.db.query(
                "SELECT * FROM schedule_jobs WHERE enabled = 1 "
                "AND next_run IS NOT NULL AND next_run <= ? "
                "ORDER BY next_run ASC",
                (now,),
            )
        except Exception as exc:  # noqa: BLE001
            record_failure("scheduler.catch_up_query", exc)
            return []
        results = []
        for row in rows:
            row = dict(row)
            if not self._dependency_ok(row):
                continue
            if self._is_blackout_day(row, now):
                self._skip_blackout(row, now)
                continue
            # every due job goes through its missed-fire policy — a merely
            # late job with the default fire_now policy simply fires, which
            # is the historical catch-up contract.
            try:
                outcome = self._apply_missed_fire(
                    row, now, cutoff=cutoff, trigger_source="catchup")
                if outcome is not None:
                    results.append(outcome)
            except Exception:  # noqa: BLE001
                _log.exception("scheduler catch-up crashed: %s", row.get("id"))
        return results

    # ── execution ────────────────────────────────────────────────────────────
    def tick(self) -> list[dict[str, Any]]:
        """Run everything due right now. Returns the outcomes (for tests too).

        Due jobs are dispatched onto a bounded worker pool
        (``max_concurrent`` threads) instead of running inline: jobs
        genuinely overlap now, so a stuck job no longer stalls the tick
        loop, the redelivery sweep, or the other due jobs — and
        ``overlap_policy=concurrent`` runs concurrently for real.  The
        pool is per-tick (no leaked threads, no interpreter-exit hangs);
        the tick still waits for every dispatched job and returns the
        outcomes in dispatch order.  Each job's wall clock is still capped
        by its ``run_timeout_s`` (else the scheduler default).

        Also drives the notification redelivery queue (throttled to
        ``redeliver_interval``) so a scheduled job whose delivery failed
        keeps retrying with backoff on its own — the scheduler no longer
        depends on the watch loop for that.
        """
        if self.db is None:
            return []
        self._last_tick_at = time.time()
        now = self._last_tick_at
        _tick_start_errors = self._tick_errors
        try:
            due = self.db.query(
                "SELECT * FROM schedule_jobs WHERE enabled = 1 AND next_run IS NOT NULL "
                "AND next_run <= ? ORDER BY next_run ASC",
                (now,),
            )
        except Exception as exc:  # noqa: BLE001
            # H-25: a query failure is NOT "no jobs due" — the rows
            # were never read. Record + (after a streak) alert, and
            # return: the jobs stay due and re-queue on the next tick.
            self._note_tick_query_failure(exc)
            return []
        self._tick_query_failures = 0
        self._tick_query_alerted = False
        defer_heavy, pressure_reasons = self._pressure_gate()
        # Ghosts first: a worker abandoned by an earlier run is still a
        # live thread doing that job's work.  Prod each live one (its run
        # already recorded failed, so aborting its current SQLite step
        # discards nothing) — one prod at abandonment is not enough: the
        # job's own error handling catches the abort and moves on to the
        # next DB call, where it can wedge again.  Best-effort, never
        # raises; a worker in network/LLM work is unaffected.
        self._prod_abandoned_workers()
        results: list[dict[str, Any]] = []
        runnable: list[dict[str, Any]] = []
        ran_job_ids: set[str] = set()
        for row in due:
            row = dict(row)
            job_id = row["id"]
            if not self._dependency_ok(row):
                # dependency hasn't succeeded yet — leave for a later tick
                continue
            if self._is_blackout_day(row, now):
                # exclusion calendar: skip without running, advance
                self._skip_blackout(row, now)
                continue
            # missed firing?  the job's own policy decides (fire/skip/advance)
            lateness = now - float(row.get("next_run") or now)
            if lateness > self.missed_grace_s:
                try:
                    outcome = self._apply_missed_fire(row, now)
                    if outcome is not None:
                        results.append(outcome)
                        ran_job_ids.add(job_id)
                except Exception:  # noqa: BLE001
                    self._tick_errors += 1
                    _log.exception("scheduler missed-fire handling crashed: %s",
                                   job_id)
                continue
            # overlap: a previous run of THIS job is still executing —
            # or was abandoned while still alive.  An abandoned worker
            # is a live thread, not a finished run: _execute drops the
            # job from _active the moment the guarded run returns, so
            # without this check the next tick starts a second worker
            # while the first still runs, and the abandoned count grows
            # (2026-11-19: news poll 1 → 2 abandoned workers across two
            # firings four minutes apart; 2026-12-04: cognitive loop
            # 1 → 2 → 3 across three firings one minute apart).  A
            # live ghost is a HARD gate: no second worker starts beside
            # one under ANY overlap policy — the policy below governs
            # genuinely-active overlaps only.  The deferred firing
            # re-checks after _GHOST_RECHECK_S instead of sleeping out
            # the whole cadence.
            with self._lock:
                overlapping = job_id in self._active
            ghost = False
            if not overlapping:
                # abandoned_count() takes self._lock itself (a plain
                # Lock), so this runs outside the with-block above.
                ghost = self.abandoned_count(job_id) > 0
                overlapping = ghost
            if overlapping:
                if ghost:
                    self._defer_ghost(row, now)
                    continue
                policy = str(row.get("overlap_policy") or "concurrent").strip().lower()
                if policy == "skip":
                    self._skip_overlap(
                        row, now,
                        reason=("skipped: previous run still active "
                                "(overlap_policy=skip)"))
                    continue
                if policy == "queue":
                    # leave it for the next tick rather than dropping it
                    continue
                # concurrent: fall through and run alongside the active one
            # resource pressure: heavy jobs defer (never drop) this tick
            if defer_heavy and self._is_heavy(row):
                self._deferrals[job_id] = self._deferrals.get(job_id, 0) + 1
                n = self._deferrals[job_id]
                _log.warning(
                    "scheduler: deferring heavy job %s (%s, deferral #%d) — "
                    "resource pressure [%s]; stays pending, retried next tick",
                    job_id, row.get("name"), n,
                    "; ".join(pressure_reasons) if pressure_reasons else "no reasons")
                if n == 1 or n % 10 == 0:
                    self._ledger("deferred", job_id,
                                 f"{row.get('name')}: deferred under resource "
                                 f"pressure (#{n})",
                                 metadata={"reasons": pressure_reasons})
                continue
            runnable.append(row)
        if runnable:
            # the pool IS the max_concurrent bound: at most this many run
            # at once, the rest queue inside the pool; the tick waits for
            # all of them so the outcomes contract is unchanged.
            if self.db.is_memory:
                # SQLite :memory: databases are per-connection — a worker
                # thread would see an empty database.  In-memory DBs only
                # exist in tests/CLI; production always uses a file DB.
                # Run inline (serial) instead of dispatching.
                for row in runnable:
                    try:
                        results.append(self._execute(row))
                        ran_job_ids.add(row["id"])
                    except Exception:  # noqa: BLE001 - one job must not kill the tick
                        self._tick_errors += 1
                        _log.exception("scheduler job crashed: %s",
                                       row.get("id"))
            else:
                with self._lock:
                    self._running_jobs += len(runnable)
                try:
                    with ThreadPoolExecutor(
                            max_workers=self.max_concurrent,
                            thread_name_prefix="sched-job") as pool:
                        futures = [pool.submit(self._execute, row)
                                   for row in runnable]
                        for row, fut in zip(runnable, futures):
                            try:
                                results.append(fut.result())
                                ran_job_ids.add(row["id"])
                            except Exception:  # noqa: BLE001 - one job must not kill the tick
                                self._tick_errors += 1
                                _log.exception("scheduler job crashed: %s",
                                               row.get("id"))
                finally:
                    with self._lock:
                        self._running_jobs -= len(runnable)
        for job_id in ran_job_ids:
            self._prune_runs(job_id)
        self._maybe_redeliver()
        # H-25: the tick also drives the mission watchdog.
        self._tick_mission_watchdog()
        # Error-budget heartbeat: a clean tick is success; any job crash
        # or tick-level error is failure. Feeds real scheduler ratios.
        try:
            from ..core.error_system import heartbeat
            heartbeat("scheduler", self._tick_errors == _tick_start_errors)
        except Exception as exc:  # noqa: BLE001 - telemetry never breaks the tick
            record_failure("scheduler.tick_heartbeat", exc)
        return results

    def _defer_ghost(self, row: dict[str, Any], now: float, *,
                     trigger_source: str = "tick") -> None:
        """Defer this firing: a previous run's worker is still alive.

        A live ghost is a HARD gate, independent of overlap_policy:
        no second worker ever starts beside one (2026-12-04: the
        cognitive loop stacked three live workers because its policy
        was concurrent and the retry re-fired through the tick).  The
        schedule advances only by the short re-check delay, not the
        full interval — the job re-fires soon after the ghost dies
        instead of sleeping out its whole cadence.  Recorded skipped
        (never a failure, never paged, no retry consumed).  Safe
        against permanent disablement: `abandoned_count()` prunes
        dead threads, so the gate lifts the moment the ghost exits.
        """
        job_id = row["id"]
        next_run = now + self._GHOST_RECHECK_S
        with self.db.transaction():
            self.db.execute(
                "UPDATE schedule_jobs SET next_run = ?, updated_at = ? "
                "WHERE id = ?",
                (next_run, time.time(), job_id),
            )
        reason = ("skipped: previous run abandoned, worker still alive "
                  "(ghost gate — no second worker while one lives)")
        self._record_run(job_id, now, 0.0, False, reason, 0,
                         trigger_source, status="skipped")
        self._ledger("skipped", job_id, f"{row.get('name')}: {reason}")
        _log.info("scheduler: job %s (%s) %s", job_id, row.get("name"),
                  reason)

    def _skip_overlap(self, row: dict[str, Any], now: float,
                      *, reason: str | None = None) -> None:
        """Drop this firing because the previous run is still active
        (``overlap_policy=skip``); the schedule advances normally."""
        job_id = row["id"]
        next_run, still_enabled = self._next_after_run(row, now)
        with self.db.transaction():
            self.db.execute(
                "UPDATE schedule_jobs SET next_run = ?, enabled = ?, "
                "updated_at = ? WHERE id = ?",
                (next_run, 1 if still_enabled else 0, time.time(), job_id),
            )
        reason = reason or ("skipped: previous run still active "
                            "(overlap_policy=skip)")
        self._record_run(job_id, now, 0.0, False, reason, 0, "tick",
                         status="skipped")
        self._ledger("skipped", job_id, f"{row.get('name')}: {reason}")
        _log.info("scheduler: job %s (%s) %s", job_id, row.get("name"), reason)

    def _prod_abandoned_workers(self) -> int:
        """Re-interrupt every live abandoned worker, once per tick.

        One prod at abandonment aborts the worker's current SQLite
        step, but the job's own error handling catches that abort and
        moves on to the next DB call — where it can wedge again.  A
        ghost that is still stepping gets prodded on every tick until
        it unwinds or dies; a ghost in network/LLM work is unaffected
        (the interrupt only aborts a SQLite step).  Best-effort, never
        raises.  Returns how many workers were prodded.
        """
        prodded = 0
        try:
            job_ids = list(self._abandoned.keys())
        except Exception:  # noqa: BLE001 - diagnostics never break ticks
            return 0
        for job_id in job_ids:
            for entry in self.abandoned_workers(job_id):
                worker = entry.get("thread")
                if worker is None:
                    continue
                try:
                    if self._interrupt_worker_db(worker):
                        prodded += 1
                except Exception:  # noqa: BLE001 - prod is best-effort
                    _log.debug("scheduler: ghost prod failed",
                               exc_info=True)
        if prodded:
            _log.debug("scheduler: re-interrupted %d abandoned worker(s)",
                       prodded)
        return prodded

    #: Run states that mean the firing never executed (AA-67).
    _NON_RUN_STATUSES = ("skipped", "missed", "suppressed", "throttled")

    @staticmethod
    def _run_status(row: dict[str, Any]) -> str:
        """A run row's true state (AA-67): its stored status, or —
        for legacy rows written before the status column — ran /
        failed derived from the ok bit."""
        return (row.get("status") or "").strip().lower() or (
            "ran" if row.get("ok") else "failed")

    def _record_run(self, job_id: str, started: float, seconds: float,
                    ok: bool, result: str, retry_attempt: int,
                    trigger_source: str, status: str = "") -> None:
        """Land one row in ``schedule_runs`` — the durable per-execution
        history.  Best-effort: a broken history table must never break a
        job's bookkeeping.

        ``status`` is the firing's true state (AA-67): derived as
        ran/failed from ``ok`` for real executions; non-executions
        pass skipped/missed explicitly, and a non-run status can
        never be journaled as ok — the guard forces ok off, so the
        success bit only ever describes a run that happened."""
        status = (status or "").strip().lower()
        if status in self._NON_RUN_STATUSES:
            ok = False
        elif not status:
            status = "ran" if ok else "failed"
        try:
            with self.db.transaction():
                self.db.execute(
                    """INSERT INTO schedule_runs
                       (id, job_id, started_at, finished_at, seconds, ok,
                        status, result, retry_attempt, trigger_source)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (new_id("run"), job_id, started, started + seconds,
                     seconds, 1 if ok else 0, status,
                     (result or "")[:2000],
                     int(retry_attempt or 0), trigger_source),
                )
        except Exception:  # noqa: BLE001
            _log.debug("schedule_runs record failed for %s", job_id,
                       exc_info=True)

    def _prune_runs(self, job_id: str) -> None:
        """Trim ``schedule_runs`` to the newest ``run_history_limit`` rows.

        K8s ``successfulJobsHistoryLimit`` as per-job data: years of
        uptime must not grow the history table forever.  Best-effort —
        pruning must never break a job's bookkeeping.
        """
        if self.db is None:
            return
        try:
            with self.db.transaction():
                self.db.execute(
                    "DELETE FROM schedule_runs WHERE job_id = ? AND id NOT IN "
                    "(SELECT id FROM schedule_runs WHERE job_id = ? "
                    "ORDER BY started_at DESC, rowid DESC LIMIT ?)",
                    (job_id, job_id, self.run_history_limit),
                )
        except Exception:  # noqa: BLE001
            _log.debug("schedule_runs prune failed for %s", job_id,
                       exc_info=True)

    def prune_run_history(self, ref: str | None = None) -> int:
        """Prune run history now.  Returns rows deleted (best-effort).

        ``ref`` limits pruning to one job (id/name/prefix); None prunes
        every job with history.
        """
        if self.db is None:
            return 0
        job_ids: list[str]
        if ref:
            row = self._find(ref)
            job_ids = [row["id"]] if row else []
        else:
            try:
                job_ids = [r["job_id"] for r in self.db.query(
                    "SELECT DISTINCT job_id FROM schedule_runs")]
            except Exception as exc:  # noqa: BLE001
                record_failure("scheduler.prune_job_ids", exc)
                return 0
        deleted = 0
        for job_id in job_ids:
            try:
                with self.db.transaction():
                    cur = self.db.execute(
                        "DELETE FROM schedule_runs WHERE job_id = ? AND id NOT IN "
                        "(SELECT id FROM schedule_runs WHERE job_id = ? "
                        "ORDER BY started_at DESC, rowid DESC LIMIT ?)",
                        (job_id, job_id, self.run_history_limit))
                    deleted += cur.rowcount or 0
            except Exception:  # noqa: BLE001
                _log.debug("schedule_runs prune failed for %s", job_id,
                           exc_info=True)
        return deleted

    def recent_runs(self, ref: str, *, limit: int = 20) -> list[dict[str, Any]]:
        """Per-execution history for one job, newest first."""
        row = self._find(ref)
        if row is None or self.db is None:
            return []
        try:
            rows = self.db.query(
                "SELECT * FROM schedule_runs WHERE job_id = ? "
                "ORDER BY started_at DESC LIMIT ?",
                (row["id"], max(1, int(limit))),
            )
        except Exception as exc:  # noqa: BLE001
            record_failure("scheduler.recent_runs", exc)
            return []
        out: list[dict[str, Any]] = []
        for r in rows:
            # AA-67: ``ok`` reads True only for a run that executed
            # and succeeded; a skipped/missed firing carries its
            # true state in ``status`` (legacy rows derive it).
            status = self._run_status(r)
            out.append({
                "job_id": r["job_id"],
                "started_at": r["started_at"],
                "seconds": round(float(r.get("seconds") or 0.0), 2),
                "ok": status == "ran" and bool(r.get("ok")),
                "status": status,
                "result": (r.get("result") or "")[:300],
                "retry_attempt": int(r.get("retry_attempt") or 0),
                "trigger_source": r.get("trigger_source") or "",
            })
        return out

    def _maybe_redeliver(self) -> int:
        """Throttled sweep of the notification redelivery queue.

        Runs at most once per ``redeliver_interval`` — the backoff clock
        on each row decides what's actually attempted, so a dead channel
        is never hammered.  Never raises.
        """
        now = time.time()
        if now - self._last_redeliver_at < self.redeliver_interval:
            return 0
        self._last_redeliver_at = now
        try:
            redelivered = self.notifier.redeliver()
        except Exception:  # noqa: BLE001 - delivery is best-effort
            _log.debug("scheduler redeliver sweep failed", exc_info=True)
            return 0
        if redelivered:
            _log.info("scheduler redelivered %d queued notification(s)",
                      redelivered)
        return redelivered

    def run_now(self, ref: str) -> dict[str, Any]:
        row = self._find(ref)
        if not row:
            raise LookupError(f"no job {ref!r}")
        return self._execute(dict(row), trigger_source="manual")

    def _classify_run_failure(self, exc: BaseException) -> dict[str, Any]:
        """Classify a guarded-run failure for the retry decision.

        A declared failure is the job's own verdict — never
        retryable. Anything else goes through the shared error
        intelligence (one dialect for retryable-ness); the
        classifier runs in-memory (``store_path=""``) so a failure
        never does disk I/O on its way out, and it is cached on the
        scheduler so a failed run does not rebuild it. Never raises:
        an unclassifiable failure has no verdict (``None``) and the
        old policy stands. The verdict is TRI-STATE: ``True`` when
        the catcher knows the failure is transient, ``False`` when
        it knows retrying cannot fix it, ``None`` when it does not
        know. Only a KNOWN verdict overrules the old policy — a
        matched pattern (or a learned fix) is a verdict, and a
        validation or configuration class by type is a verdict too
        (retrying a bad input or a missing setting never fixes it).
        An unclassified error, or a type class with no retry verdict,
        is unknown: the old policy (configured max_retries, no
        floor) applies unchanged.
        """
        if isinstance(exc, _DeclaredFailure):
            return {"retryable": False, "category": "declared"}
        try:
            from ..core.error_intelligence import (
                ErrorCategory,
                ErrorIntelligence,
            )

            intel = getattr(self, "_run_failure_intel", None)
            if intel is None:
                intel = ErrorIntelligence(store_path="")
                self._run_failure_intel = intel
            analysis = intel.analyze(
                exc, context={"subsystem": "scheduler"})
            if analysis.fix_source in ("pattern", "learned"):
                retryable: bool | None = bool(analysis.retryable)
            elif analysis.category in (
                    ErrorCategory.VALIDATION,
                    ErrorCategory.CONFIGURATION):
                retryable = False
            else:
                retryable = None
            return {"retryable": retryable,
                    "category": analysis.category.value}
        except Exception:  # noqa: BLE001 - classification never fails the run
            return {"retryable": None, "category": "unknown"}

    def _run_payload(self, row: dict[str, Any]) -> dict[str, Any]:
        """Run one payload; return the box (result/doc/silent or error).

        The shared payload runner: the guarded worker and the
        detached thread both run through here, so a payload behaves
        identically on either path.  A failure is a result (in
        ``box["error"]``), never a raise.
        """
        box: dict[str, Any] = {}
        try:
            payload = json.loads(row.get("payload") or "{}")
            if row["payload_kind"] == "message":
                box["result"] = self._run_message(payload)
            elif row["payload_kind"] == "tool":
                box["result"], box["doc"], box["silent"] = \
                    self._run_tool_report(
                        payload, job_name=str(row.get("name") or ""),
                        routine=self._is_routine(row))
            else:
                box["result"], box["doc"], box["silent"] = \
                    self._run_command_report(
                        payload, job_name=str(row.get("name") or ""),
                        routine=self._is_routine(row))
        except Exception as exc:  # noqa: BLE001 - a job failure is a result
            box["error"] = exc
        return box

    def _run_payload_guarded(
        self, row: dict[str, Any], timeout_s: float
    ) -> tuple[bool, str, bool, bool, Any, Any]:
        """Execute the job payload with a wall-clock cap.

        Returns ``(ok, summary, timed_out, declared, doc, silent)`` —
        ``declared`` marks a failure the payload's own result value
        declared (see :class:`_DeclaredFailure`), as opposed to a
        machinery failure; ``doc`` is the Formatting-F3 presentation
        Doc for a successful tool run (see :mod:`.job_reports`), or
        None for every other payload/outcome; ``silent`` is the
        scheduled-silence reason for a successful no-op run (the run
        journals, nothing posts — owner law 2026-11-05), else None.
        With ``timeout_s <= 0`` the payload runs inline (no cap);
        otherwise it runs on a daemon worker thread and a join past
        the cap abandons the worker — the tick loop is never blocked
        forever by a stuck tool or command.

        Watchdog (2026-11-11 scheduler incident): the join runs in
        short slices and each slice samples the worker thread's
        stack, so a timeout names the stuck call instead of the
        wall — a job must never reach the wall without saying what
        hung.  The abandoned worker is RECORDED (see
        :attr:`_abandoned` / :meth:`abandoned_count`): repeated
        timeouts of one job no longer pile up daemon threads in
        silence, and the failure alert carries the outstanding
        count.  The timeout detail also lands on
        :attr:`_last_guard_timeout` for the alert's reason line.

        Thread budget (2026-12-08 OOM incident): payload threads are
        BOUNDED, not merely recorded — the start gate
        (:meth:`_reserve_payload_slot`) reserves one slot per
        running payload (at most ``max_concurrent``) and caps live
        abandoned workers across all jobs.  A starved box defers
        the job with backoff instead of crashing: a ``RuntimeError``
        from ``worker.start()`` is classified retryable
        ("thread_starved"), never raised.
        """
        # Fresh failure classification for this run only: a stale
        # retryable flag from an earlier run must never retry this one.
        self._last_run_failure = None
        box: dict[str, Any] = {}
        # Progress channel (owner 2026-12-09): the worker gets a
        # self-report reporter bound to its thread (diagnosis only —
        # self-report NEVER extends the deadline).  The deadline
        # extends only on OBSERVED progress: the worker is registered
        # in the progress ledger with the job's declared unit/total,
        # and the system's own organs report their activity to that
        # ledger as the work flows through them.
        reporter = ProgressReporter()
        try:
            progress_unit = str(row.get("progress_unit") or "").strip()
        except Exception:  # noqa: BLE001 - a bad row never breaks the run
            progress_unit = ""
        try:
            progress_total = float(row.get("progress_total") or 0.0)
        except (TypeError, ValueError):
            progress_total = 0.0

        def _target() -> None:
            _progress_local.reporter = reporter
            _register_progress_worker(
                threading.get_ident(), unit=progress_unit,
                total=progress_total)
            try:
                box.update(self._run_payload(row))
            finally:
                # The reporter and the ledger observation belong to
                # this run only; a leaked binding would let a later
                # job on a reused thread report into a dead run's
                # deadline.
                _unregister_progress_worker(threading.get_ident())
                _progress_local.reporter = None

        if timeout_s <= 0:
            _target()
        else:
            # The thread name carries the JOB name, not just the run
            # id: when a job holds the database write lock for minutes,
            # the holder error names the thread — and "sched-job-
            # own-domain-mail-sweep-01M87M2F" tells the reader which job
            # it is, where "sched-job-01M87M2F" never did. (Live
            # 2026-12-03: two holders identified only by run-id prefix.)
            job_slug = re.sub(
                r"[^a-z0-9]+", "-",
                str(row.get("name") or "").strip().lower())[:32].strip("-")
            worker = threading.Thread(
                target=_target, daemon=True,
                name=f"sched-job-{job_slug or 'job'}-"
                     f"{str(row.get('id') or '?')[:8]}")
            # Start gate (2026-12-08 OOM incident): the payload thread
            # and the live abandoned workers share one exact budget.
            # A starved box defers the job with backoff instead of
            # crashing the catch-up out of _execute — the gate reserves
            # the slot, the finally below releases it.
            gate_reason = self._reserve_payload_slot()
            if gate_reason is not None:
                self._last_run_failure = {
                    "retryable": True, "category": "thread_starved"}
                _log.warning(
                    "scheduler: deferring job %s (%s) — %s",
                    row.get("id"), row.get("name"), gate_reason)
                return (False,
                        f"job failed: {gate_reason} — deferred with "
                        "backoff; the box is out of threads",
                        False, False, None, None)
            try:
                try:
                    worker.start()
                except RuntimeError as exc:
                    # Thread starvation is a transient machinery
                    # failure, not a job failure: classify it
                    # retryable so _execute schedules the retry with
                    # backoff and advances next_run, instead of
                    # leaving the job due to spin on every tick.
                    _log.warning(
                        "scheduler: cannot start worker thread for job "
                        "%s (%s): %s — deferred with backoff",
                        row.get("id"), row.get("name"), exc)
                    self._last_run_failure = {
                        "retryable": True, "category": "thread_starved"}
                    return (False,
                            f"job failed: cannot start worker thread "
                            f"(thread starvation — {exc}) — deferred "
                            "with backoff; the box is out of threads",
                            False, False, None, None)
                # Slice the join so the watchdog can sample the worker's
                # stack while it runs — a single join(timeout_s) would
                # only learn the thread was alive, never WHAT it was in.
                # The samples are ALSO histogrammed: a timeout that only
                # reports the last sample cannot tell whether the stuck
                # call owned the whole wall or was merely where the
                # thread happened to be when the wall hit.
                deadline = time.monotonic() + float(timeout_s)
                last_stack = ""
                samples: Counter[str] = Counter()
                # Observed progress, not aliveness, not self-report
                # (owner 2026-12-09): the deadline is a SILENCE
                # window.  It extends only when the OBSERVED position
                # in the progress ledger moves — the system's own
                # organs reporting their own activity as the work
                # flows through them.  A heartbeat, a self-report,
                # or a re-report of the same observed position never
                # extends it.  A job whose observed position is
                # frozen for a whole window is abandoned; a job
                # whose observed position keeps moving is slow, not
                # stuck, and runs as long as it keeps progressing.
                # (No observation yet is {}, not None — an empty
                # observation must not extend the deadline once.)
                last_seen_units: dict[str, Any] = {}
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    worker.join(min(self._WATCHDOG_SLICE_S, remaining))
                    if not worker.is_alive():
                        break
                    snap = _snapshot_progress_for(worker.ident or 0)
                    if snap is not None:
                        units = snap["units"]
                        if units != last_seen_units:
                            last_seen_units = dict(units)
                            deadline = time.monotonic() + float(timeout_s)
                    last_stack = self._sample_worker_stack(worker)
                    if last_stack:
                        samples[last_stack] += 1
                if worker.is_alive():
                    job_id = str(row.get("id") or "")
                    job_name = str(row.get("name") or "")
                    stuck = last_stack or "unknown (no stack sample)"
                    self._record_abandoned(job_id, worker, last_stack,
                                           timeout_s)
                    outstanding = self.abandoned_count(job_id)
                    # Teardown, not just a record: an abandoned worker is
                    # never stopped by Python, but its SQLite step CAN be
                    # aborted — interrupt its thread-local connection so
                    # a stuck fetchall unwinds, its transaction rolls
                    # back, and the process-wide write lock is released
                    # instead of being held forever by a thread nobody
                    # waits on anymore. Best-effort: a worker stuck in a
                    # network call (not a SQLite step) is unaffected.
                    interrupted = self._interrupt_worker_db(worker)
                    detail = ""
                    if samples:
                        top = "; ".join(
                            f"{frame} ~{n * self._WATCHDOG_SLICE_S:.0f}s"
                            for frame, n in samples.most_common(3))
                        detail += f" — where the time went: {top}"
                    lock_summary, lock_info = self._db_lock_summary()
                    if lock_summary:
                        detail += f" — db: {lock_summary}"
                    detail += (" — db interrupt sent to the stuck worker"
                               if interrupted else
                               " — db interrupt not sent "
                               "(no live db connection for the worker)")
                    # Observed progress at the wall: what the organs
                    # saw the worker doing ("" when it was silent).
                    # A self-report is recorded here for diagnosis
                    # but never counted as progress.
                    observed = ""
                    try:
                        observed = _describe_progress_for(
                            worker.ident or 0)
                    except Exception:  # noqa: BLE001 - diagnosis is best-effort
                        observed = ""
                    if observed:
                        detail += f" — observed progress: {observed}"
                    else:
                        detail += " — observed progress: none (silent)"
                    _self_value, _self_has, _self_at = reporter.snapshot()
                    if _self_has:
                        detail += (f" — self-reported: {_self_value!r} "
                                   "(not progress)")
                    # Diagnose the stuck call and attempt recovery of
                    # the wedged subsystem — live, not decoration.
                    detail += self._diagnose_and_heal_abandonment(
                        job_id, job_name, worker, stuck, samples,
                        timeout_s, interrupted, observed)
                    self._last_guard_timeout = {
                        "stuck": stuck, "abandoned": outstanding,
                        "timeout_s": float(timeout_s),
                        "samples": dict(samples),
                        "interrupted": interrupted,
                        "db_lock": lock_info,
                        "observed_progress": observed,
                    }
                    # A timeout is a transient failure: the payload hung,
                    # most often on a stuck DB step or a slow network —
                    # the watchdog already interrupted its DB step — so
                    # the run earns a retry (the ghost gate defers the
                    # re-firing until the abandoned worker dies).
                    self._last_run_failure = {
                        "retryable": True, "category": "timeout"}
                    # Honest status (owner 2026-12-09): the job did not
                    # FAIL — the system abandoned it.  The worker may
                    # still be running; the outcome is unknown.
                    return (False,
                            f"job abandoned: timed out after {timeout_s:g}s "
                            f"silent in {stuck} (worker abandoned; "
                            f"{outstanding} abandoned worker(s) "
                            f"outstanding for {job_name!r}; the stuck "
                            f"call may still be running){detail}",
                            True, False, None, None)
            finally:
                # Release the reserved slot on every exit — normal
                # finish, timeout, or an unexpected raise in the
                # join loop.  A leaked slot would shrink the bound
                # until the scheduler could start nothing at all.
                self._release_payload_slot()

        if "error" in box:
            self._last_run_failure = self._classify_run_failure(
                box["error"])
            return (False, f"job failed: {box['error']}", False,
                    isinstance(box["error"], _DeclaredFailure), None, None)
        return True, str(box.get("result") or ""), False, False, \
            box.get("doc"), box.get("silent")

    #: Watchdog slice: how often the guarded join samples the
    #: worker thread's stack while waiting out the wall.
    _WATCHDOG_SLICE_S = 5.0

    #: Ghost re-check delay: how far a firing deferred by the ghost gate
    #: is pushed out (2026-12-04). Short on purpose — the job re-fires
    #: soon after the ghost dies instead of sleeping out its whole
    #: cadence — and long enough that the tick does not spin on it.
    _GHOST_RECHECK_S = 60.0

    @staticmethod
    def _sample_worker_stack(worker: threading.Thread) -> str:
        """The worker thread's current call, innermost-first.

        ``"evolution.py:1070:EvolutionAgent.verify → subprocess.py:…:run"``
        — the stuck call first, so a timeout names it.  Empty when
        the thread has no live frame (not started / just returned).
        Never raises: sampling must not break the join.
        """
        try:
            import sys as _sys

            frames = _sys._current_frames()
            frame = frames.get(worker.ident or 0)
            if frame is None:
                return ""
            parts: list[str] = []
            depth = 0
            while frame is not None and depth < 3:
                code = frame.f_code
                fname = str(code.co_filename or "?").rsplit("/", 1)[-1]
                parts.append(
                    f"{fname}:{frame.f_lineno}:{code.co_qualname}")
                frame = frame.f_back
                depth += 1
            return " → ".join(parts)
        except Exception:  # noqa: BLE001 - sampling is best-effort
            return ""

    def _record_abandoned(self, job_id: str, worker: threading.Thread,
                          last_stack: str, timeout_s: float) -> None:
        """File one abandoned worker under its job, pruning the dead.

        Also sets the worker thread's ``_scheduler_abandoned`` flag:
        the worker itself cannot be stopped by Python, but a loop
        that checks :func:`current_worker_abandoned` at natural
        checkpoints unwinds promptly with an honest partial result
        instead of lingering.
        """
        if not job_id:
            return
        with contextlib.suppress(Exception):  # noqa: BLE001 - best-effort
            worker._scheduler_abandoned = True  # type: ignore[attr-defined]
        with self._lock:
            entries = [e for e in self._abandoned.get(job_id, [])
                       if e.get("thread") is not None
                       and e["thread"].is_alive()]
            entries.append({
                "thread": worker,
                "started_at": time.time(),
                "last_stack": last_stack,
                "timeout_s": float(timeout_s),
            })
            self._abandoned[job_id] = entries

    def _interrupt_worker_db(self, worker: threading.Thread) -> bool:
        """Abort the abandoned worker's pending SQLite step, if any.

        The worker thread itself cannot be stopped, but its
        thread-local DB connection can be interrupted from here
        (``Database.interrupt_thread``): a stuck fetchall aborts at
        the next step and the worker unwinds — its transaction rolls
        back and the write lock is released — instead of lingering
        with the lock held. Never raises; False when there is no db
        or no live connection for the worker.
        """
        try:
            db = getattr(self, "db", None)
            interrupt = getattr(db, "interrupt_thread", None) \
                if db is not None else None
            if interrupt is None or not worker.ident:
                return False
            return bool(interrupt(worker.ident))
        except Exception:  # noqa: BLE001 - teardown is best-effort
            return False

    def _diagnose_and_heal_abandonment(
        self, job_id: str, job_name: str, worker: threading.Thread,
        stuck: str, samples: Counter[str], timeout_s: float,
        interrupted: bool, observed: str,
    ) -> str:
        """Diagnose the stuck call and attempt recovery. Live, not decoration.

        Error intelligence fingerprints the stuck call — what it was
        stuck in, classified, learned (shared with the retry
        classifier's in-memory intel, so a recurring wedge is learned
        once) — and the self-heal executor attempts recovery of the
        wedged subsystem: the stuck worker's DB step is interrupted
        and the write lock must come free; a lock still held BY THIS
        worker falls back to restarting the write path.  Returns a
        one-line outcome for the run record.  Never raises: a
        diagnosis or recovery that itself fails is recorded, not
        swallowed.
        """
        diagnosis = ""
        intel = None
        try:
            from ..core.error_intelligence import ErrorIntelligence

            intel = getattr(self, "_run_failure_intel", None)
            if intel is None:
                intel = ErrorIntelligence(store_path="")
                self._run_failure_intel = intel
            exc = TimeoutError(
                f"worker abandoned after {timeout_s:g}s silent in {stuck}")
            analysis = intel.analyze(
                exc,
                context={"subsystem": "scheduler",
                         "job": job_name, "job_id": job_id,
                         "stuck": stuck,
                         "samples": dict(samples),
                         "db_interrupted": interrupted,
                         "observed_progress": observed},
                include_stack=False)
            diagnosis = (f"diagnosed: {analysis.category.value} "
                         f"[{analysis.fingerprint[:16]}] "
                         f"(seen {analysis.group_count}x)")
            if analysis.learned_fix:
                diagnosis += f" — learned fix: {analysis.learned_fix}"
        except Exception as exc:  # noqa: BLE001 - diagnosis never breaks the run
            diagnosis = f"diagnosis failed: {exc}"
        recovery = ""
        try:
            from ..core.selfheal import SelfHealingExecutor

            def _recover() -> bool:
                # Primary recovery: the write lock must come free.  The
                # abandonment branch already interrupted the worker's
                # DB step — that attempt is the interrupt, and this
                # recovery must not prod the worker a second time for
                # one abandonment (the tick's re-interrupt accounting
                # counts prods per abandonment).  This recovery's job
                # is to VERIFY the lock came free and escalate when it
                # did not: a lock still held BY THIS worker means the
                # wedge survived the interrupt, so raise and the
                # executor falls back to restarting the write path.  A
                # lock held by ANOTHER worker is not this abandonment's
                # wedge — restarting would kill that job's transaction,
                # so it is not our recovery.
                _summary, info = self._db_lock_summary()
                holder = (info or {}).get("write_lock_holder") or {}
                if holder and holder.get("ident") == worker.ident:
                    raise RuntimeError(
                        "write lock still held by the abandoned worker")
                return True

            def _verify(_result: Any) -> bool:
                _summary, info = self._db_lock_summary()
                holder = (info or {}).get("write_lock_holder") or {}
                return holder.get("ident") != worker.ident

            def _restart_write_path() -> bool:
                db = getattr(self, "db", None)
                if db is None:
                    raise RuntimeError("no db to restart")
                restart = getattr(db, "restart_write_agents", None) \
                    or getattr(db, "restart_writer_actor", None)
                if restart is None:
                    raise RuntimeError("no write-path restart available")
                return bool(restart())

            executor = SelfHealingExecutor(
                subsystem="scheduler", intelligence=intel)
            outcome = executor.execute(
                _recover,
                context={"operation": "abandoned_worker_recovery",
                         "job": job_name, "job_id": job_id,
                         "stuck": stuck},
                fallbacks=[("restart_write_path", _restart_write_path)],
                verify=_verify)
            recovery = (f"recovery: {outcome.status}"
                        + (f" via {outcome.strategy_used}"
                           if outcome.strategy_used else "")
                        + (" (verified)" if outcome.verified else
                           " (not verified)")
                        + (f" — {outcome.degraded_reason}"
                           if outcome.degraded_reason else ""))
        except Exception as exc:  # noqa: BLE001 - recovery never breaks the run
            recovery = f"recovery failed: {exc}"
        return f" — {diagnosis}; {recovery}"

    def _db_lock_summary(self) -> tuple[str, dict[str, Any]]:
        """One-line DB lock state for a stuck-call report.

        Returns (summary, raw lock_state dict). The summary names the
        write-lock holder + hold time, the journal mode actually
        achieved, the WAL size, and open transactions — the facts
        that decide whether a stuck job is lock-blocked, WAL-starved,
        or elsewhere. ("", {}) when there is no db or no lock_state.
        """
        try:
            db = getattr(self, "db", None)
            state_fn = getattr(db, "lock_state", None) \
                if db is not None else None
            if state_fn is None:
                return "", {}
            info = state_fn()
            if not isinstance(info, dict):
                return "", {}
        except Exception:  # noqa: BLE001 - diagnostics never break alerts
            return "", {}
        holder = info.get("write_lock_holder") or {}
        if holder:
            held = f"write-lock held by {holder.get('thread', '?')} " \
                   f"{holder.get('held_s', '?')}s"
        else:
            held = "write-lock free"
        wal = info.get("wal_bytes")
        wal_s = f"{wal / 1048576:.1f}MB" \
            if isinstance(wal, (int, float)) and wal >= 0 else "?"
        summary = (f"{held}; journal {info.get('journal_mode', '?')}; "
                   f"wal {wal_s}; open txns "
                   f"{info.get('open_transactions', '?')}")
        return summary, info

    def abandoned_count(self, job_id: str) -> int:
        """Live abandoned workers outstanding for this job (pruned)."""
        with self._lock:
            entries = [e for e in self._abandoned.get(str(job_id), [])
                       if e.get("thread") is not None
                       and e["thread"].is_alive()]
            self._abandoned[str(job_id)] = entries
            return len(entries)

    def total_abandoned_count(self) -> int:
        """Live abandoned workers outstanding across ALL jobs (pruned).

        The per-job ghost gate cannot see the pile-up: ten jobs timing
        out once each is ten live threads.  This is the number the
        start gate budgets against.
        """
        total = 0
        for job_id in list(self._abandoned.keys()):
            total += self.abandoned_count(job_id)
        return total

    def _reserve_payload_slot(self) -> str | None:
        """Reserve one payload-thread slot, or return why it cannot.

        The check and the reservation are one atomic step under
        ``_payload_start_lock``: two concurrent callers cannot both
        pass when one slot remains.  Returns None once the slot is
        reserved (the caller releases it in a finally after the
        join); otherwise a loud reason the caller returns as the
        run's failure.  The worker thread's ``_target`` never takes
        this lock, and the only other taker is the release — so the
        lock can never deadlock against the join.
        """
        with self._payload_start_lock:
            if self._payload_in_flight >= self.max_concurrent:
                return ("payload thread bound reached "
                        f"({self._payload_in_flight}/"
                        f"{self.max_concurrent} payload threads already "
                        "running — the box is out of threads)")
            # The cap gates on abandoned ALONE: a new start is only
            # safe if, were it to time out, abandoned stays within
            # the cap.  (A combined in_flight + abandoned check
            # would let abandoned grow past the cap whenever no
            # payload is running — the cap would be no cap at all.)
            abandoned = self.total_abandoned_count()
            if abandoned >= self._max_total_abandoned:
                return ("abandoned worker cap reached "
                        f"({abandoned} live abandoned "
                        f"workers, cap {self._max_total_abandoned} — "
                        "the box is out of threads)")
            self._payload_in_flight += 1
            return None

    def _release_payload_slot(self) -> None:
        """Release a payload-thread slot reserved by the start gate."""
        with self._payload_start_lock:
            self._payload_in_flight -= 1

    def abandoned_workers(self, job_id: str) -> list[dict[str, Any]]:
        """Live abandoned-worker records for this job (pruned)."""
        with self._lock:
            entries = [e for e in self._abandoned.get(str(job_id), [])
                       if e.get("thread") is not None
                       and e["thread"].is_alive()]
            self._abandoned[str(job_id)] = entries
            return [dict(e) for e in entries]

    def _execute_detached(self, row: dict[str, Any], started: float,
                          trigger_source: str) -> dict[str, Any]:
        """Dispatch a detached job off the tick loop; return at once.

        A job that declares ``detached`` has work going through no
        instrumented organ (a raw blocking library call): it is
        silent, indistinguishable from stuck from the outside, so it
        never runs on the tick's worker and is never abandoned for
        being slow.  The payload runs on its own daemon thread — not
        counted against the tick's ``max_concurrent`` budget, not
        subject to the abandoned-worker cap, not joined.  The tick
        records the dispatch (status ``detached``) and advances the
        schedule; the completion callback records the real outcome
        when the job finishes.
        """
        job_id = row["id"]
        job_name = row["name"]
        now = started

        def _detached_target() -> None:
            try:
                progress_unit = str(row.get("progress_unit") or "").strip()
            except Exception:  # noqa: BLE001 - a bad row never breaks the run
                progress_unit = ""
            try:
                progress_total = float(row.get("progress_total") or 0.0)
            except (TypeError, ValueError):
                progress_total = 0.0
            _register_progress_worker(
                threading.get_ident(), unit=progress_unit,
                total=progress_total)
            try:
                box = self._run_payload(row)
            finally:
                _unregister_progress_worker(threading.get_ident())
            self._finish_detached(row, started, box, trigger_source)

        thread = threading.Thread(
            target=_detached_target, daemon=True,
            name=f"sched-detached-{str(job_name)[:24]}-"
                 f"{str(job_id)[:8]}")
        thread.start()
        next_run, still_enabled = self._next_after_run(row, now)
        summary = ("job dispatched detached; running off the tick loop "
                   "(never abandoned for being slow)")
        with self.db.transaction():
            self.db.execute(
                "UPDATE schedule_jobs SET last_run = ?, last_result = ?, "
                "next_run = ?, enabled = ?, updated_at = ? WHERE id = ?",
                (now, summary[:2000], next_run,
                 1 if still_enabled else 0, time.time(), row["id"]),
            )
        self._record_run(job_id, started, 0.0, True, summary, 0,
                         trigger_source, status="detached")
        self._ledger("run", job_id,
                     f"{job_name}: {summary[:160]}",
                     cost_seconds=0.0, ok=True,
                     learned="dispatched detached; completion recorded "
                             "on finish",
                     metadata={"kind": row.get("kind"),
                               "payload_kind": row.get("payload_kind"),
                               "trigger_source": trigger_source,
                               "detached": True})
        self._emit_bus("scheduler.job.finished", {
            "job_id": job_id, "name": job_name, "kind": row.get("kind"),
            "ok": True, "seconds": 0.0, "will_retry": False,
            "retry_count": 0, "timed_out": False,
            "trigger_source": trigger_source,
            "detached": True,
        })
        return {
            "id": job_id, "name": job_name, "ok": True,
            "result": summary[:2000], "seconds": 0.0,
            "next_run": next_run, "will_retry": False,
            "retry_count": 0, "timed_out": False,
            "silent": False,
            "trigger_source": trigger_source,
            "detached": True,
        }

    def _finish_detached(self, row: dict[str, Any], started: float,
                         box: dict[str, Any],
                         trigger_source: str) -> None:
        """Record a detached job's real outcome when it finishes.

        Runs on the detached thread.  The run row is append-only
        (the durable history); ``last_result`` is updated only when
        no newer dispatch has happened since this one, so a detached
        job outliving its own interval never clobbers a newer
        dispatch's record.  A detached failure pages like any
        failure — the dispatch recorded no outcome, so this is the
        job's only failure report.  Never raises: a broken completion
        record must not kill the thread.
        """
        try:
            job_id = row["id"]
            job_name = row["name"]
            seconds = round(time.time() - started, 2)
            if "error" in box:
                ok = False
                summary = f"job failed: {box['error']}"
                status = "failed"
            else:
                ok = True
                summary = str(box.get("result") or "")
                status = "ran"
            current = self._find(row["id"])
            if current is not None and \
                    float(current.get("last_run") or 0.0) == started:
                with self.db.transaction():
                    self.db.execute(
                        "UPDATE schedule_jobs SET last_result = ? "
                        "WHERE id = ?",
                        (summary[:2000], job_id),
                    )
            self._record_run(job_id, started, seconds, ok, summary, 0,
                             trigger_source, status=status)
            self._ledger("run", job_id,
                         f"{job_name}: {summary[:160]}",
                         cost_seconds=seconds, ok=ok,
                         learned="detached job finished",
                         metadata={"kind": row.get("kind"),
                                   "payload_kind": row.get("payload_kind"),
                                   "trigger_source": trigger_source,
                                   "detached": True})
            self._emit_bus("scheduler.job.finished", {
                "job_id": job_id, "name": job_name, "kind": row.get("kind"),
                "ok": ok, "seconds": seconds, "will_retry": False,
                "retry_count": 0, "timed_out": False,
                "trigger_source": trigger_source,
                "detached": True,
            })
            if not ok:
                try:
                    from .job_reports import failure_doc

                    self.notifier.publish(
                        "schedule", f"❌ scheduled: {job_name}", "",
                        doc=failure_doc(job_name, summary),
                        output_kind="scheduled",
                        output_meta={"job": job_name, "ok": False,
                                     "attempt": f"run:{started:.6f}"},
                        alert_hints={"failed": True, "subject": job_name,
                                     "reason": summary[:500]},
                    )
                except Exception:  # noqa: BLE001 - the alert never breaks completion
                    record_failure("scheduler.detached_notify",
                                   RuntimeError("detached alert failed"))
        except Exception:  # noqa: BLE001 - completion never raises
            _log.debug("detached completion failed for %s", row.get("id"),
                       exc_info=True)
        finally:
            # The detached job leaves _active only when it finishes —
            # the overlap gate saw it as running the whole time.
            with self._lock:
                self._active.discard(row.get("id", ""))

    def _execute(self, row: dict[str, Any], *,
                 trigger_source: str = "tick") -> dict[str, Any]:
        started = time.time()
        now = started
        job_id = row["id"]
        job_name = row["name"]
        # H-25 atomic claim: a second process that already claimed
        # this firing makes this execution a no-op (not a duplicate).
        # run_now() also flows through here, so manual runs claim too.
        _claim = self._claim_job(job_id, now=now)
        if _claim is None:
            _log.warning("scheduler: job %s already claimed by another "
                         "driver — skipping this firing", job_id)
            return {"id": job_id, "name": job_name, "ok": False,
                    "result": "skipped: already claimed by another driver",
                    "seconds": 0.0, "next_run": row.get("next_run"),
                    "will_retry": False, "retry_count": 0,
                    "timed_out": False, "silent": False,
                    "trigger_source": trigger_source}
        try:
            return self._execute_claimed(row, trigger_source=trigger_source,
                                         _claim=_claim, started=started)
        finally:
            self._release_claim(job_id, _claim)

    def _execute_claimed(self, row: dict[str, Any], *,
                         trigger_source: str = "tick",
                         _claim: str | None = None,
                         started: float | None = None) -> dict[str, Any]:
        started = time.time() if started is None else started
        now = started
        job_id = row["id"]
        job_name = row["name"]
        # a real run clears any pressure-deferral streak
        self._deferrals.pop(job_id, None)
        self._emit_bus("scheduler.job.started", {
            "job_id": job_id, "name": job_name, "kind": row.get("kind"),
            "payload_kind": row.get("payload_kind"),
            "trigger_source": trigger_source,
        })
        with self._lock:
            self._active.add(job_id)
        _detached = False
        try:
            # Detached (owner 2026-12-09): a job whose work goes
            # through no instrumented organ is silent — it runs off
            # the tick loop on its own thread, never on the tick's
            # worker, never abandoned for being slow.  It stays in
            # _active until its completion callback finishes it, so
            # the overlap gate sees it — the finally below must not
            # discard it at dispatch.
            if row.get("detached"):
                _detached = True
                return self._execute_detached(row, started,
                                              trigger_source)
            # the per-job cap wins; 0 falls back to the scheduler default
            timeout_s = float(row.get("run_timeout_s") or 0.0) or self.wall_seconds
            # Fresh watchdog detail for this run only: a stale timeout
            # from an earlier run must never name this run's failure.
            self._last_guard_timeout = None
            ok, summary, timed_out, declared, report_doc, \
                silent_reason = self._run_payload_guarded(row, timeout_s)
        finally:
            if not _detached:
                with self._lock:
                    self._active.discard(job_id)
        # -- retry policy -------------------------------------------------
        # On failure, if retries remain, schedule the retry with the job's
        # backoff strategy (constant | linear | exponential, capped,
        # jittered) instead of reporting the failure.  retry_count tracks
        # consecutive failures; it resets on success.
        #
        # Classified retry (reliability sweep): the failure's own
        # classification decides, not the configured count alone. A
        # retryable failure (database locked, timeout, rate limit,
        # network) earns at least one retry even when the job never
        # configured one — a transient blip must not kill a daily job
        # until tomorrow. A non-retryable failure (code bug, validation,
        # declared failure) earns none, however max_retries is set:
        # retrying it only re-runs a doomed job. An UNKNOWN failure
        # (no verdict from the classifier) keeps the old policy
        # exactly: retry up to the configured max, no floor.
        max_retries = int(row.get("max_retries") or 0)
        retry_delay = max(10.0, float(row.get("retry_delay") or 60))
        backoff = str(row.get("backoff") or "exponential")
        backoff_max_s = max(60.0, float(row.get("backoff_max_s") or 3600.0))
        backoff_jitter = min(0.9, max(0.0, float(row.get("backoff_jitter") or 0.0)))
        retry_count = int(row.get("retry_count") or 0)
        will_retry = False
        if not ok:
            _failure = getattr(self, "_last_run_failure", None) or {}
            _retryable = _failure.get("retryable")
            if _retryable is True:
                effective_max = max(max_retries, 1)
            elif _retryable is False:
                effective_max = 0
            else:
                effective_max = max_retries
        else:
            effective_max = max_retries
        if not ok and retry_count < effective_max:
            will_retry = True
            retry_count += 1
            delay = _backoff_delay(backoff, retry_delay, retry_count,
                                  max_s=backoff_max_s, jitter=backoff_jitter,
                                  rng=self._rng)
            next_run = now + delay
            still_enabled = True
            # mark the in-flight retry in the result so the owner sees it
            summary = (f"{summary} (retry {retry_count}/{effective_max} "
                       f"in {int(delay)}s, {backoff} backoff)")
        else:
            if ok:
                retry_count = 0  # success resets the streak
            next_run, still_enabled = self._next_after_run(row, now)
        # transition-only failure alerts: a job that keeps failing pages
        # ONCE (on the first failure of the streak), not on every run.
        # The previous result is read before the row is updated.  An
        # abandoned previous run counts as a bad previous run too —
        # the owner was already told the job was abandoned, so the
        # next abandonment does not page again.
        prev_result = str(row.get("last_result") or "")
        prev_failed = prev_result.startswith("job failed") \
            or prev_result.startswith("job abandoned")
        with self.db.transaction():
            self.db.execute(
                "UPDATE schedule_jobs SET last_run = ?, last_result = ?, next_run = ?, "
                "enabled = ?, retry_count = ?, updated_at = ? WHERE id = ?",
                (now, summary[:2000], next_run, 1 if still_enabled else 0,
                 retry_count, time.time(), row["id"]),
            )
        seconds = round(time.time() - started, 2)
        # durable per-execution history + unified autonomy ledger.
        # Honest status (owner 2026-12-09): an abandoned run records
        # status "abandoned", never "failed" — the job didn't fail,
        # the system gave up on it.  FAILED means the job's own
        # logic failed (a payload that raises records failed).
        self._record_run(job_id, started, seconds, ok, summary,
                         retry_count if will_retry else 0, trigger_source,
                         status="abandoned" if timed_out else "")
        learned = ""
        if will_retry:
            learned = (f"failed; retry {retry_count}/{effective_max} scheduled "
                       f"({backoff} backoff)")
        elif not ok and not will_retry and max_retries:
            _failure = getattr(self, "_last_run_failure", None) or {}
            if _failure.get("retryable") is False:
                learned = ("not retried — failure is not retryable "
                           f"({_failure.get('category') or 'unknown'})")
            else:
                learned = "retries exhausted - owner alerted"
        elif timed_out:
            learned = "run timed out; worker abandoned"
        elif ok and silent_reason:
            # Scheduled silence (owner law, 2026-11-05): the run DID
            # execute and records ok — the journal is its only trace.
            learned = (f"quiet run — {silent_reason}; "
                       "journaled, not posted")
        self._ledger("run", job_id,
                     f"{job_name}: {summary[:160]}",
                     cost_seconds=seconds, ok=ok, learned=learned,
                     metadata={"kind": row.get("kind"),
                               "payload_kind": row.get("payload_kind"),
                               "trigger_source": trigger_source,
                               "will_retry": will_retry,
                               "timed_out": timed_out,
                               "silent": bool(ok and silent_reason)})
        self._emit_bus("scheduler.job.finished", {
            "job_id": job_id, "name": job_name, "kind": row.get("kind"),
            "ok": ok, "seconds": seconds, "will_retry": will_retry,
            "retry_count": retry_count, "timed_out": timed_out,
            "trigger_source": trigger_source,
        })
        # alert the owner - durable + multi-channel via the notifier.
        # Failures alert on the failure transition only (a stuck job must
        # not page every run). Successes notify too, except for routine
        # jobs (the job's own ``routine`` flag — quiet bookkeeping whose
        # successes would spam).  Message payloads are the exception the
        # other way round: the message itself was already delivered to
        # the owner's DM by _run_message - a second "job ran" alert
        # would double-send.
        alert = True
        if will_retry:
            alert = False  # retry pending - don't page until retries exhaust
        if not ok and prev_failed:
            alert = False  # still failing - the owner already knows
        if ok and self._is_routine(row):
            alert = False  # routine job succeeded - silent
        if not ok and declared and self._is_routine(row):
            # A routine job's value-declared failure is the job's own
            # report, and routine systems publish their own events (the
            # immune sampler's errors are the canonical case: its tool
            # already notified, with specifics).  The run still
            # RECORDS failed — bookkeeping tells the truth — but the
            # generic alert must not double-page what the system
            # itself reported.  Machinery failures of routine jobs
            # have no other reporter and still page (unchanged).
            alert = False
        if ok and row.get("payload_kind") == "message":
            alert = False  # the message itself already went out
        if ok and silent_reason:
            alert = False  # scheduled silence: nothing to report
        if alert:
            # Doc 15's semantic dedupe keys a job-class candidate on
            # its attempt: with none, every failure episode of this
            # job would collapse into one identity and a job that
            # recovered and failed again would never page again.
            # The execution's start stamp IS the episode's attempt —
            # failure alerts fire once per episode, on its first run.
            alert_meta = {"job": job_name, "ok": ok,
                          "attempt": f"run:{started:.6f}"}
            try:
                # The alert is the job's own report, and the job is
                # passed through so the push gets ADAPTIVE buttons
                # about that job (Recall / Jobs / Re-run), never the
                # stale Retry/Expand/Next from an old command.
                # Formatting F3: a tool run's report is a presentation
                # Doc (see _run_tool_report / job_reports) and a
                # failure's report is an error Doc carrying the
                # failure text — the Notifier renders either per
                # platform and stores its canonical body.  Formatting
                # F7: command payloads publish Docs the same way
                # (see _run_command_report); only residual string
                # results take the legacy path below: the summary
                # string cut at a line boundary, never mid-line.
                # ``last_result`` keeps the stored string form in
                # every branch.  A failure publish is classified for
                # the alert policy (Pass 7 completion): a failed job
                # is a failure-to-resolve event and pages as one,
                # its subject the job's name.
                title = f"{'✅' if ok else '❌'} scheduled: {job_name}"
                if report_doc is not None:
                    self.notifier.publish(
                        "schedule", title, "", doc=report_doc,
                        output_kind="scheduled",
                        output_meta=alert_meta,
                    )
                elif not ok:
                    from .job_reports import (chat_failure_line,
                                              command_failure_doc,
                                              failure_doc)

                    _fail_doc = failure_doc(job_name, summary)
                    if row.get("payload_kind") == "command":
                        try:
                            _cmd = str((json.loads(
                                row.get("payload") or "{}") or {}
                            ).get("command") or "")
                        except Exception:  # noqa: BLE001 - name is a bonus
                            _cmd = ""
                        if _cmd:
                            _fail_doc = command_failure_doc(
                                job_name, _cmd, summary)
                    # The alert names the ONE failure mode that
                    # actually happened (2026-11-11 scheduler
                    # incident: the policy line used to list three
                    # possible modes without saying which) — and it
                    # names it SHORT.  The old reason was the stored
                    # summary's first line, capped at 500 chars: for
                    # a timeout that line is one giant sampled stack
                    # chain, so the policy line arrived in the DM as
                    # a second wall of Windows paths (2026-11-19
                    # screenshots).  The short line carries the same
                    # facts — the stuck call, the abandoned count —
                    # and the full text stays in the run record.
                    _reason = chat_failure_line(summary)
                    self.notifier.publish(
                        "schedule", title, "",
                        doc=_fail_doc,
                        output_kind="scheduled",
                        output_meta=alert_meta,
                        alert_hints={"failed": True, "subject": job_name,
                                     "reason": _reason},
                    )
                else:
                    body_lines = summary.splitlines()
                    body = "\n".join(body_lines[:40])
                    if len(body_lines) > 40:
                        body += f"\n… (+{len(body_lines) - 40} more lines)"
                    self.notifier.publish(
                        "schedule", title, body,
                        output_kind="scheduled",
                        output_meta=alert_meta,
                    )
            except Exception as exc:  # noqa: BLE001
                record_failure("scheduler.execute_notify", exc)
                _log.debug("scheduler notification failed")
        return {
            "id": job_id, "name": job_name, "ok": ok,
            "result": summary[:2000], "seconds": seconds,
            "next_run": next_run, "will_retry": will_retry,
            "retry_count": retry_count, "timed_out": timed_out,
            "silent": bool(ok and silent_reason),
            "trigger_source": trigger_source,
        }

    def _run_message(self, payload: dict[str, Any]) -> str:
        """Deliver the literal message text to the owner's DM.

        The old behavior returned ``"sent: ..."`` without pushing anything
        to a chat surface.  Now the text goes through the Notifier — every
        live owner channel receives it — and the notification row stays in
        the DB (pending redelivery) when no channel is live.  ``force=True``:
        the owner explicitly scheduled this message, so it bypasses dedupe
        and the notifier feature flag.  Empty payloads still raise (that is
        a broken job, not a quiet no-op).
        """
        text = str(payload.get("text") or "").strip()
        if not text:
            raise ValueError("empty message payload")
        outcome = self.notifier.publish("message", text, force=True)
        if outcome.get("delivered"):
            channel = outcome.get("channel") or "chat"
            return f"sent via {channel}: {text[:200]}"
        state = outcome.get("delivery_state") or "pending"
        _log.warning("scheduled message stored undelivered (%s): %r",
                     state, text[:80])
        return f"stored ({state}): {text[:200]}"

    def _run_tool(self, payload: dict[str, Any]) -> str:
        text, _doc, _silent = self._run_tool_report(payload)
        return text

    def _run_tool_report(self, payload: dict[str, Any], *,
                         job_name: str = "",
                         routine: bool = False) -> tuple[str, Any, Any]:
        """Run a tool payload; return ``(stored string, report Doc,
        silence reason)`` — the silence reason is None when the run
        has something to report (see :func:`.job_reports.noop_reason`).

        The string is the run's stored form — ``"{tool}:\\n"`` plus
        the legacy :func:`render_tool_value` rendering — byte-identical
        to what the scheduler has always recorded in ``last_result``
        (the Pass #71/#75 suites pin its content; failure-transition
        and dependency logic read its ``"job failed"`` counterpart).
        The Doc (Formatting F3, :mod:`.job_reports`) is the
        *published* form — the report the owner reads — or None when
        it could not be built; building it never fails the run.
        """
        tool = str(payload.get("tool") or "").strip()
        args = payload.get("args") or {}
        if not isinstance(args, dict):
            raise ValueError("tool payload 'args' must be an object")
        tools = getattr(self.context, "tools", None)
        if tools is None:
            raise RuntimeError("no tool registry on this context")
        # Brain gate (braindispatch F4): a job has no slash kind, so
        # the classification is the tool's own derived flag (rule 3).
        # Standalone tools run exactly as today. A needs-brain tool
        # with no model up runs its deterministic part and the stored
        # text carries the honest note (NO_MODEL_BEHAVIOUR="answer");
        # under "hold" the job does not run at all — the held text
        # records ok so the run neither pages nor retries (the next
        # scheduled firing is the retry).
        try:
            from .partner.brain_dispatch import (
                consult_tool,
                no_model_note,
            )

            _decision = consult_tool(tool, self.context)
        except Exception:  # noqa: BLE001 - the gate never eats the job
            _decision = None
        _note = ""
        if _decision is not None \
                and _decision.mode == "needs_brain" \
                and not _decision.brain_available:
            if _decision.hold:
                return (f"{tool}:\nheld by the brain gate — no model "
                        "up; job not run (NO_MODEL_BEHAVIOUR=hold)",
                        None, "held by the brain gate — no model up")
            _note = no_model_note(tool)
        # Routine/system-actor authority: a scheduled job can never
        # present an interactive confirmation, so it presents a
        # per-job scoped RoutineGrant instead (mode configurable:
        # scoped default | allowlist | token | confirm | unlimited).
        # This is what unblocks confirmable routine ticks such as
        # __snapshot_prune_tick__ (fs.delete) and __dunning_tick__
        # (confirm=True), which were denied on every firing.
        _authority = self.routine_authority(
            job_name, tool, payload, routine=routine, args=args)
        outcome = tools.call(tool, capabilities=self.grant_for_tool(tool),
                             **_authority, **args)
        if not outcome.ok:
            raise RuntimeError(f"tool {tool} failed: {getattr(outcome.error, 'message', outcome.error)}")
        value = outcome.value
        # Human-readable, never a raw JSON dump: a dict result reaches
        # the owner as ``key: value`` lines (bounded at 30 lines so a
        # big result stays a summary, not a wall).
        if isinstance(value, str):
            text = value
        else:
            from ..core.tool_render import render_tool_value

            text = render_tool_value(value, max_lines=30)
        # The registry outcome vouches only for the call machinery; a
        # tool VALUE can declare its own failure ({"ok": False, ...} —
        # see _declared_failure).  A declared failure IS a failed run:
        # raise through the same channel a registry Err takes, so the
        # run records failed with the error text preserved instead of
        # reading as a success in history/stats.
        declared = _declared_failure(value)
        if declared is not None:
            raise _DeclaredFailure(f"tool {tool} failed: {declared or text}")
        doc = None
        silent = None
        try:
            from .job_reports import job_report_doc, noop_reason

            doc = job_report_doc(tool, value, job_name=job_name)
            silent = noop_reason(tool, value)
        except Exception:  # noqa: BLE001 - a report bug must not fail the job
            _log.debug("job report build failed for tool %s", tool,
                       exc_info=True)
        text = f"{tool}:\n{text}"
        if _note:
            # The brain's part was missing for a needs-brain tool:
            # the deterministic part ran, and the stored text says so.
            text += f"\n\n{_note}"
        return text, doc, silent

    def _run_command(self, payload: dict[str, Any]) -> str:
        text, _doc, _silent = self._run_command_report(payload)
        return text

    def _run_command_report(self, payload: dict[str, Any], *,
                            job_name: str = "",
                            routine: bool = False) -> tuple[str, Any, Any]:
        """Run a command payload; return ``(stored string, report
        Doc, silence reason)``.

        The string is the run's stored form — ``exit=N`` plus the
        head of stdout — byte-identical to what the scheduler has
        always recorded.  The Doc (Formatting F7, the F3 residue:
        :func:`.job_reports.command_report_doc`) is the *published*
        form — stdout as prose/detail, the command and its exit
        code as facts — or None when it could not be built; building
        it never fails the run.  Declared failures (nonzero exit,
        timeout) raise exactly as they always have, before any Doc
        exists; the failure report is built at the publish site from
        the failure text (see :func:`.job_reports.command_failure_doc`).
        """
        command = str(payload.get("command") or "").strip()
        if not command:
            raise ValueError("empty command payload")
        tools = getattr(self.context, "tools", None)
        if tools is None:
            raise RuntimeError("no tool registry on this context")
        # Same brain gate as the tool payloads (F4): a command runs
        # through the shell_run tool, so the tool's own derived flag
        # decides. shell_run is standalone today, so this is a no-op
        # unless a future shell_run ever needs the brain.
        try:
            from .partner.brain_dispatch import (
                consult_tool,
                no_model_note,
            )

            _decision = consult_tool("shell_run", self.context)
        except Exception:  # noqa: BLE001 - the gate never eats the job
            _decision = None
        _note = ""
        if _decision is not None \
                and _decision.mode == "needs_brain" \
                and not _decision.brain_available:
            if _decision.hold:
                return ("held by the brain gate — no model up; "
                        "command not run (NO_MODEL_BEHAVIOUR=hold)",
                        None, "held by the brain gate — no model up")
            _note = no_model_note("shell_run")
        _authority = self.routine_authority(
            job_name, "shell_run", payload, routine=routine,
            args={"command": command})
        outcome = tools.call(
            "shell_run", command=command,
            capabilities=self.grant_for_command(),
            **_authority,
        )
        if not outcome.ok:
            raise RuntimeError(f"command failed: {getattr(outcome.error, 'message', outcome.error)}")
        value = outcome.value or {}
        stdout = str(value.get("stdout") or "")[:1200]
        # A command declares failure the unix way: a nonzero exit code
        # (or the sandbox's own timeout flag).  Recording "exit=3" as a
        # successful run was the same lie as the ok:False tool value —
        # fail through the raised channel, output preserved.  A value
        # with NO exit_code declares nothing and keeps the old reading.
        if isinstance(value, dict):
            exit_code = value.get("exit_code")
            if value.get("timed_out") or (
                    isinstance(exit_code, int) and exit_code != 0):
                detail = stdout or str(value.get("stderr") or "")[:600]
                raise _DeclaredFailure(
                    f"command failed: exit={exit_code}"
                    + (f": {detail}" if detail else ""))
        doc = None
        silent = None
        try:
            from .job_reports import command_report_doc

            doc = command_report_doc(job_name, command, value)
            # A clean command that printed nothing has nothing to
            # report (scheduled silence) — stderr counts as output.
            if value.get("exit_code") == 0 and not stdout.strip() \
                    and not str(value.get("stderr") or "").strip():
                silent = "command finished with no output"
        except Exception:  # noqa: BLE001 - a report bug must not fail the job
            _log.debug("command report build failed for %r", command,
                       exc_info=True)
        text = (f"exit={value.get('exit_code')}\n{stdout}".strip())
        if _note:
            text += f"\n\n{_note}"
        return text, doc, silent

    # ── loop ─────────────────────────────────────────────────────────────────
    def start(self, *, catch_up: bool = True,
              catch_up_max_age_hours: float = 24.0) -> bool:
        if self._thread is not None and self._thread.is_alive():
            return False
        if catch_up:
            try:
                caught = self.catch_up_on_startup(
                    max_age_hours=catch_up_max_age_hours)
                if caught:
                    _log.info("scheduler caught up %d missed job(s)", len(caught))
            except Exception:  # noqa: BLE001
                _log.exception("scheduler catch-up failed")
        self._stop.clear()
        self._started_at = time.time()
        self._thread = threading.Thread(target=self._loop, name="scheduler", daemon=True)
        self._thread.start()
        _log.info("scheduler started (tick %.0fs)", self.tick_seconds)
        return True

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=self.tick_seconds + 5)
            self._thread = None

    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    # ── health ───────────────────────────────────────────────────────────────
    def health(self) -> dict[str, Any]:
        """Scheduler + delivery health snapshot.  Never raises.

        Powers ``/schedule health``: is the tick loop alive, when did it
        last run, what fires next, what ran last, and is anything stuck
        in the delivery queue (retryable / dead-lettered).  ``ok`` is
        False when the loop died after start or the delivery queue is
        backing up — the owner-visible answer to "is my scheduler alive".
        """
        out: dict[str, Any] = {
            "ok": True,
            "reasons": [],
            "notes": [],
            "running": False,
            "tick_seconds": self.tick_seconds,
            "started_at": self._started_at,
            "last_tick_at": self._last_tick_at,
            "last_tick_age_s": None,
            "tick_errors": self._tick_errors,
            "jobs": {"total": 0, "enabled": 0, "due_now": 0},
            "next_job": None,
            "last_job": None,
            "overlaps": {"active": [], "count": 0},
            "deferred": {},
            "recent_runs": [],
            "delivery": {
                "queue": {"retryable": 0, "held": 0, "dead": 0},
                "live_owner_channels": [],
                "termux_fallback": False,
            },
        }
        try:
            alive = self.running()
            out["running"] = alive
            # loop state: running | not-started (this instance never spun
            # the thread — CLI/test contexts) | stopped (start() was
            # called but the thread died — a real degradation).
            out["loop_state"] = ("running" if alive
                                 else ("stopped" if self._started_at
                                       else "not-started"))
            if self._last_tick_at:
                out["last_tick_age_s"] = round(time.time() - self._last_tick_at, 1)
            jobs = self.list_jobs()
            now = time.time()
            enabled = [j for j in jobs if j.get("enabled")]
            out["jobs"] = {
                "total": len(jobs),
                "enabled": len(enabled),
                "due_now": sum(1 for j in enabled
                               if (j.get("next_run") or 0) <= now),
            }
            upcoming = sorted(
                (j for j in enabled if j.get("next_run")),
                key=lambda j: j["next_run"])
            if upcoming:
                nxt = upcoming[0]
                out["next_job"] = {
                    "name": nxt["name"],
                    "next_run_iso": nxt.get("next_run_iso"),
                    "in_s": max(0, round(nxt["next_run"] - now)),
                }
            ran = [j for j in jobs if j.get("last_run")]
            if ran:
                last = max(ran, key=lambda j: j["last_run"])
                out["last_job"] = {
                    "name": last["name"],
                    "last_result": (last.get("last_result") or "")[:120],
                    "ok": not str(last.get("last_result") or "")
                            .startswith("job failed"),
                }
            try:
                out["delivery"]["queue"] = self.notifier.queue_depth()
            except Exception as exc:  # noqa: BLE001 - queue depth is best-effort
                record_failure("scheduler.health_queue_depth", exc)
            out["delivery"]["live_owner_channels"] = self._live_owner_channels()
            try:
                out["delivery"]["termux_fallback"] = bool(
                    self.notifier.termux_fallback_available())
            except Exception as exc:  # noqa: BLE001
                record_failure("scheduler.health_termux_fallback", exc)
            # execution depth: what is running now, what pressure deferred,
            # and the last few executions across all jobs.
            try:
                with self._lock:
                    active_ids = sorted(self._active)
                by_id = {j["id"]: j.get("name", j["id"]) for j in jobs}
                out["overlaps"] = {
                    "active": [by_id.get(i, i) for i in active_ids],
                    "count": len(active_ids),
                }
            except Exception as exc:  # noqa: BLE001 - a failed probe is
                # a health fact, never a silent hole (AA-71): record
                # it and let the verdict say the section is missing.
                record_failure("scheduler.health_overlaps", exc)
                out["reasons"].append(
                    "overlaps probe failed — running-now state unknown")
            out["deferred"] = dict(self._deferrals)
            try:
                rows = self.db.query(
                    "SELECT r.*, j.name AS job_name FROM schedule_runs r "
                    "LEFT JOIN schedule_jobs j ON j.id = r.job_id "
                    "ORDER BY r.started_at DESC LIMIT 5",
                ) if self.db is not None else []
                out["recent_runs"] = [
                    {
                        "job": r.get("job_name") or r["job_id"],
                        # AA-67: ok means ran-and-succeeded; a
                        # skipped firing shows its state, not success.
                        "ok": (self._run_status(r) == "ran"
                               and bool(r.get("ok"))),
                        "status": self._run_status(r),
                        "seconds": round(float(r.get("seconds") or 0.0), 2),
                        "result": (r.get("result") or "")[:100],
                        "trigger_source": r.get("trigger_source") or "",
                    }
                    for r in rows
                ]
            except Exception as exc:  # noqa: BLE001 - history is
                # best-effort, but its failure is a health fact
                # (AA-71), not a silent hole in an ok:true verdict.
                record_failure("scheduler.health_recent_runs", exc)
                out["reasons"].append(
                    "recent-runs probe failed — run history unknown")
            # verdict — "stopped" degrades; "not-started" is informational
            # (CLI/test contexts never spin the loop; the live runtime does).
            reasons = out["reasons"]
            if out["loop_state"] == "stopped":
                reasons.append("tick loop died after start() — jobs only "
                               "fire on manual /schedule run; restart the "
                               "runtime")
            if out["loop_state"] == "not-started":
                out["notes"].append("tick loop not started in this process — "
                                    "automatic firing needs the live runtime")
            if out["delivery"]["queue"]["dead"]:
                reasons.append(
                    f"{out['delivery']['queue']['dead']} notification(s) "
                    "dead-lettered (delivery retries exhausted)")
            if (out["delivery"]["queue"]["retryable"] >= 5
                    and not out["delivery"]["live_owner_channels"]
                    and not out["delivery"]["termux_fallback"]):
                reasons.append(
                    f"{out['delivery']['queue']['retryable']} notification(s) "
                    "stuck retrying with no live channel and no fallback")
            out["ok"] = not reasons
        except Exception as exc:  # noqa: BLE001 - health must never raise
            out["ok"] = False
            out["reasons"].append(f"health check errored: {exc}")
        return out

    def _live_owner_channels(self) -> list[str]:
        """Owner-chat platforms running in this session right now."""
        try:
            gw = getattr(self.notifier, "gateway", None)
            if gw is None:
                return []
            partner = getattr(getattr(self.context, "settings", None),
                              "partner", None)
            raw = str(getattr(partner, "owner_chats", "") or "") if partner else ""
            status = gw.status() or {}
            live = []
            for key in raw.split(","):
                plat, _, cid = key.strip().partition(":")
                if (plat and cid
                        and status.get(plat, {}).get("running_in_session")
                        and plat.strip().lower() not in live):
                    live.append(plat.strip().lower())
            return sorted(live)
        except Exception as exc:  # noqa: BLE001 - best-effort
            record_failure("scheduler.live_owner_channels", exc)
            return []

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:  # noqa: BLE001 - the loop must outlive any tick bug
                _log.exception("scheduler tick crashed")
            self._stop.wait(self.tick_seconds)

    # ── formatting ───────────────────────────────────────────────────────────
    def _format_job(self, row: dict[str, Any]) -> dict[str, Any]:
        spec = row.get("spec", "")
        if row.get("kind") == "every":
            spec = f"every {int(float(spec))}s" if spec else spec
        elif row.get("kind") == "cron":
            spec = f"cron {spec}" if spec else spec
        elif row.get("kind") == "rrule":
            spec = f"rrule {spec}" if spec else spec
        tz = str(row.get("timezone") or "")
        if tz and row.get("kind") in ("daily", "cron", "rrule") and tz not in str(spec):
            spec = f"{spec} [{tz}]"
        next_run = row.get("next_run")
        try:
            blackout = json.loads(row.get("blackout_dates") or "[]")
            if not isinstance(blackout, list):
                blackout = []
        except (ValueError, TypeError):
            blackout = []
        return {
            "id": row["id"],
            "name": row.get("name", ""),
            "kind": row.get("kind", ""),
            "spec": spec,
            "payload_kind": row.get("payload_kind", ""),
            "enabled": bool(row.get("enabled")),
            "next_run": next_run,
            "next_run_iso": (
                datetime.fromtimestamp(next_run).strftime("%Y-%m-%d %H:%M") if next_run else None
            ),
            "last_run": row.get("last_run"),
            "last_result": (row.get("last_result") or "")[:300],
            "timezone": tz,
            "depends_on": _parse_depends(row.get("depends_on")),
            "depends_policy": str(row.get("depends_policy") or "all_ok"),
            "max_retries": int(row.get("max_retries") or 0),
            "retry_delay": float(row.get("retry_delay") or 60),
            "retry_count": int(row.get("retry_count") or 0),
            "backoff": str(row.get("backoff") or "exponential"),
            "backoff_max_s": float(row.get("backoff_max_s") or 3600.0),
            "backoff_jitter": float(row.get("backoff_jitter") or 0.0),
            "missed_fire_policy": str(row.get("missed_fire_policy") or "fire_now"),
            "overlap_policy": str(row.get("overlap_policy") or "concurrent"),
            "run_timeout_s": float(row.get("run_timeout_s") or 0.0),
            "heavy": bool(int(row.get("heavy") or 0)),
            "weight": float(row.get("weight") or 0.0),
            "blackout_dates": blackout,
            "routine": self._is_routine(row),
        }


# ── persona maintenance jobs ───────────────────────────────────────────────

PERSONA_REBUILD_JOB = "persona rebuild"
PERSONA_CURATE_JOB = "persona curate"


def ensure_persona_jobs(context: Any) -> dict[str, Any]:
    """Register the daily persona rebuild + curation jobs (idempotent).

    Moved here from memory.persona (2026-10-01): job registration belongs
    with the scheduler.  memory/ must not import agents/ (layering).
    """
    out: dict[str, Any] = {}
    for name, spec, action in (
            (PERSONA_REBUILD_JOB, "daily 03:30", "rebuild"),
            (PERSONA_CURATE_JOB, "daily 04:00", "curate")):
        try:
            sched = Scheduler(context)
            have = [j for j in sched.list_jobs() if j.get("name") == name]
        except Exception:  # noqa: BLE001 — scheduler table may not exist yet
            have = []
        if have:
            out[name] = {"already_scheduled": True}
            continue
        try:
            job = sched.add(name, spec, "tool",
                            {"tool": "memory",
                             "args": {"action": action}})
            out[name] = {"scheduled": True, "job_id": job.get("id")}
            _log.info("scheduled persona job: %s", name)
        except Exception as exc:  # noqa: BLE001
            out[name] = {"error": str(exc)}
    return out

