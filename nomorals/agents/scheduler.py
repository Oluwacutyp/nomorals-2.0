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
import sys
import threading
import time
import traceback
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, wait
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
)
from ..core.progress import (
    liveness_for as _liveness_for,
)
from ..core.progress import (
    register_worker as _register_progress_worker,
)
from ..core.progress import (
    unregister_worker as _unregister_progress_worker,
)
from ..scheduler.ensure import USER_PRESERVED_FIELDS, canonical_spec, specs_equivalent
from ..scheduler.recurrence import (
    CronSpec,
    CronTimezoneError,
)
from ..scheduler.recurrence import (
    cron_matches as _rec_cron_matches,
)
from ..scheduler.recurrence import (
    next_cron as _rec_next_cron,
)
from ..scheduler.recurrence import (
    parse_rrule as _rec_parse_rrule,
)
from .autonomy_ledger import record_ledger
from .failures import record_failure
from .notifier import Notifier

_log = get_logger(__name__)

__all__ = [
    "Scheduler",
    "canonical_spec",
    "specs_equivalent",
    "ensure_persona_jobs",
    "parse_schedule_spec",
    "parse_relative",
    "HEAVY_WEIGHT_THRESHOLD",
    "MISSED_FIRE_POLICIES",
    "OVERLAP_POLICIES",
    "BACKOFF_STRATEGIES",
    "DEPENDS_POLICIES",
    "ALERT_POLICIES",
    "REREGISTER_POLICIES",
    "ENABLE_MISSED_POLICIES",
    "BLACKOUT_ONESHOT_POLICIES",
    "DST_GAP_POLICIES",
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
#: Default only — ``Scheduler(claim_stale_after_s=...)`` /
#: ``NM_SCHEDULER_CLAIM_STALE_S`` override it.
FIRING_CLAIM_STALE_AFTER_S = 300.0

#: Failure-alert policies (per job, ``alert_on``): ``exhaustion``
#: (default — page once when retries are exhausted, or on the failure
#: itself when no retry will run), ``first`` (page on the first
#: failure of a streak), ``every`` (page every failure), ``never``.
ALERT_POLICIES = frozenset({"exhaustion", "first", "every", "never"})
#: What re-registering an identical job does to its policies.
REREGISTER_POLICIES = frozenset({"update", "keep", "error"})
#: What enabling a job whose next_run is stale does.
ENABLE_MISSED_POLICIES = frozenset({"recompute", "fire_now", "missed_policy"})
#: What a one-shot landing on a blackout day does.
BLACKOUT_ONESHOT_POLICIES = frozenset({"defer", "disable"})
#: Daily wall time inside a DST spring-forward gap.
DST_GAP_POLICIES = frozenset({"skip", "shift_forward"})


def _env_float(name: str, default: float) -> float:
    """Float config from the environment, ``default`` when unset/bad."""
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return float(default)
    try:
        return float(raw)
    except ValueError:
        _log.warning("scheduler: bad %s=%r — using %s", name, raw, default)
        return float(default)


def _canonical_json(value: Any) -> str:
    """Canonical JSON (sorted keys) for dedupe identity + storage."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      default=str)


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
    min_delay_s: float = 1.0,
) -> float:
    """Native retry-delay computation for one attempt (1-based).

    ``constant`` → base every time; ``linear`` → base × attempt;
    ``exponential`` → base × 2^(attempt-1).  The result is capped at
    ``max_s`` and perturbed by ±``jitter`` fractionally so a fleet of
    failed jobs does not retry in lockstep.  Never raises; floors at
    ``min_delay_s`` (default 1s, 0 = no floor).
    ``max_s <= 0`` means no cap (unlimited).
    """
    strategy = (strategy or "exponential").strip().lower()
    floor = max(0.0, float(min_delay_s or 0.0))
    base = max(floor, float(base_delay or floor or 0.0))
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
    if max_s and float(max_s) > 0:
        delay = min(delay, float(max_s))
    jitter = min(0.9, max(0.0, float(jitter or 0.0)))
    if jitter > 0:
        r = rng if rng is not None else random
        factor = 1.0 + (r.random() * 2.0 - 1.0) * jitter
        delay = delay * max(0.1, factor)
    return max(floor, delay)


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


def parse_schedule_spec(spec: str, *, min_interval_s: float | None = None) -> tuple[str, Any]:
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
        return "every", _parse_interval(s[6:].strip(), min_interval_s)
    if lowered.startswith("daily "):
        return "daily", _parse_daily_spec(s[6:].strip())
    if lowered.startswith("cron "):
        return "cron", _parse_cron(s[5:].strip())
    if lowered in ("@daily", "@hourly", "@weekly", "@monthly",
                   "@yearly", "@annually", "@midnight"):
        return "cron", _parse_cron(s)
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
        return "every", _parse_interval(s, min_interval_s)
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
    """Parse an ``at`` timestamp.

    Accepts naive local forms, ISO forms carrying a UTC offset
    (``2026-09-12T09:00+02:00`` / ``...Z``), and a trailing IANA zone
    name (``2026-09-12 09:00 America/New_York``) — the wall time is
    then read in that zone.  An unknown zone raises by name.
    """
    text = text.strip()
    parts = text.rsplit(None, 1)
    if len(parts) == 2 and _TZ_RE.match(parts[1]) and "/" in parts[1]:
        try:
            tz = ZoneInfo(parts[1])
        except ZoneInfoNotFoundError:
            raise ValueError(f"unknown timezone {parts[1]!r}; expected an "
                             "IANA name like 'Africa/Lagos'") from None
        for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M",
                    "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
            try:
                return datetime.strptime(parts[0], fmt).replace(
                    tzinfo=tz).timestamp()
            except ValueError:
                continue
        raise ValueError(f"could not parse a time from {text!r}")
    iso = text[:-1] + "+00:00" if text.upper().endswith("Z") else text
    try:
        parsed_iso = datetime.fromisoformat(iso)
    except ValueError:
        parsed_iso = None
    if parsed_iso is not None and parsed_iso.tzinfo is not None:
        return parsed_iso.timestamp()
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


def _parse_interval(text: str, min_interval_s: float | None = None) -> float:
    match = _INTERVAL_RE.match(text)
    if not match:
        raise ValueError(f"could not parse an interval from {text!r}")
    value = float(match.group(1))
    unit = match.group(2).lower()
    if unit not in _UNIT_SECONDS:
        raise ValueError(f"unknown interval unit {unit!r}")
    seconds = value * _UNIT_SECONDS[unit]
    floor = (_env_float("NM_SCHEDULER_MIN_INTERVAL_S", 10.0)
             if min_interval_s is None else float(min_interval_s))
    if seconds <= 0:
        raise ValueError("interval must be positive")
    if floor > 0 and seconds < floor:
        raise ValueError(
            f"intervals must be at least {floor:g} seconds "
            "(NM_SCHEDULER_MIN_INTERVAL_S / min_interval_s=0 lifts this)")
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
        raise ValueError(f"unknown timezone {tz!r}; expected an IANA name like 'Africa/Lagos'") from None
    return f"{hhmm} {tz}"


def _split_daily_detail(detail: str) -> tuple[str, str]:
    """Split a daily detail ``"HH:MM"`` / ``"HH:MM <tz>"`` → (hhmm, tz)."""
    parts = str(detail or "").strip().split(None, 1)
    hhmm = parts[0] if parts else "00:00"
    tz = parts[1].strip() if len(parts) > 1 else ""
    return hhmm, tz


def _wall_instants(day, hour: int, minute: int, tz) -> list[datetime]:
    """Real instants whose wall time in ``tz`` is day@hour:minute.

    Empty inside a spring-forward gap, two inside a fall-back
    overlap (fold 0 then fold 1) — same semantics as the cron engine.
    """
    naive = datetime(day.year, day.month, day.day, hour, minute)
    if tz is None:
        return [naive]
    out: list[datetime] = []
    seen: set[float] = set()
    for fold in (0, 1):
        cand = naive.replace(tzinfo=tz, fold=fold)
        ts = cand.timestamp()
        if ts in seen:
            continue
        back = datetime.fromtimestamp(ts, tz)
        if (back.year, back.month, back.day, back.hour, back.minute) != \
                (day.year, day.month, day.day, hour, minute):
            continue
        seen.add(ts)
        out.append(cand)
    return out


def _next_daily(hhmm: str, now: datetime, timezone: str = "",
                dst_gap: str = "skip") -> float:
    """Next wall-clock ``HH:MM`` strictly after ``now``.

    ``hhmm`` may itself carry a trailing IANA timezone
    (``"22:00 America/New_York"``); the explicit ``timezone`` argument
    wins when both are given.  An empty timezone means server-local.
    An unknown zone raises by name (never a silent local fall-back).

    DST, consistent with cron: a wall time inside the spring-forward
    gap is skipped to the next day (``dst_gap="skip"``, default) or
    shifted forward past the gap (``"shift_forward"`` — 02:30 on a
    02:00→03:00 day fires 03:30); a wall time inside the fall-back
    overlap fires at its first occurrence, and a pivot already
    between the two occurrences does not re-fire inside the repeated
    hour (the next firing is tomorrow's).
    """
    embedded_hhmm, embedded_tz = _split_daily_detail(hhmm)
    tz_name = (timezone or "").strip() or embedded_tz
    hour, minute = (int(x) for x in embedded_hhmm.split(":"))
    if not tz_name:
        candidate = now.replace(hour=hour, minute=minute, second=0,
                                microsecond=0)
        if candidate <= now:
            candidate += timedelta(days=1)
        return candidate.timestamp()
    try:
        tz = ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        raise ValueError(f"unknown timezone {tz_name!r}; expected an "
                         "IANA name like 'Africa/Lagos'") from None
    now_tz = now.astimezone(tz) if now.tzinfo is not None else \
        now.replace(tzinfo=tz)
    now_ts = now_tz.timestamp()
    day = now_tz.date()
    for offset in range(370):
        d = day + timedelta(days=offset)
        instants = _wall_instants(d, hour, minute, tz)
        if not instants:
            # Spring-forward gap: this wall time never occurs today.
            if dst_gap == "shift_forward":
                # The instant the wall clock would have shown it:
                # fold=0 arithmetic lands past the gap (02:30 EST
                # arithmetic = 03:30 EDT).
                shifted = datetime(d.year, d.month, d.day, hour,
                                   minute, tzinfo=tz, fold=0)
                if shifted.timestamp() > now_ts:
                    return shifted.timestamp()
            continue
        # Overlap: first occurrence only — if the pivot is already
        # past it (inside the repeated hour), today is done.
        if instants[0].timestamp() > now_ts:
            return instants[0].timestamp()
    raise ValueError(f"daily {hhmm!r} yields no occurrence in a year")

def _rrule_next(spec: str, dtstart_ts: float, after_ts: float,
                timezone: str = "", month_end: str = "clamp",
                ) -> float | None:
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
            raise ValueError(f"unknown timezone {timezone!r}; expected "
                             "an IANA name like 'Africa/Lagos'") from None
    dtstart = datetime.fromtimestamp(dtstart_ts, tz=tz)
    after = datetime.fromtimestamp(after_ts, tz=tz)
    rule = _rec_parse_rrule(spec, dtstart, month_end=month_end)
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
                raise ValueError(f"bad blackout_dates JSON: {raw!r}") from None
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
            raise ValueError(f"not a real date: {day!r}") from None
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


def _scheduler_width(context: Any) -> int:
    """Profile-sized default scheduler concurrency (runtune).

    Resolution: sizing envelope (live CPU/RAM/GPU/battery signals,
    consumed defensively via getattr) → build_tune(settings)
    threads/profile → detected profile.  Big machines scale up
    (workstation 24), small machines schedule narrower background
    work but keep a floor of 2 — owner/manual firings ride the
    interactive lane and are never starved, and no profile loses
    any scheduler capability.  Explicit kwarg/env always wins
    (handled by the caller).
    """
    settings = getattr(context, "settings", None)
    extras = getattr(context, "extras", None)
    tune = extras.get("tune") if isinstance(extras, dict) else None
    if tune is None and settings is not None:
        try:
            from ..core.runtune import build_tune
            tune = build_tune(settings)
        except Exception as exc:  # noqa: BLE001 - sizing never gates
            record_failure("scheduler.runtune", exc)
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
        # _profile_name dial (NM_PROFILE / settings.profile), mapped
        # onto runtune kinds; detection only when it says nothing
        # usable.
        named = _profile_name(context)
        kind = {"laptop": "pc", "desktop": "pc"}.get(named, named)
        if kind not in ("embedded", "termux", "mobile", "vps", "pc",
                        "workstation"):
            try:
                from ..core.profile import resolve_profile
                prof = resolve_profile("")
                kind = str(getattr(prof, "kind", "") or "pc").lower()
                threads = threads or max(
                    2, int(getattr(prof, "cpu", 0) or 0) * 2)
            except Exception:  # noqa: BLE001
                kind = "pc"
    # Fallback mirrors runtune SizingEnvelope bases.
    base, base_threads = {
        "embedded": (2, 2), "termux": (2, 4), "mobile": (2, 4),
        "vps": (8, 8), "pc": (12, 16), "workstation": (24, 32),
    }.get(kind, (12, 16))
    width = round(base * threads / base_threads) if threads else base
    return max(2, min(64, width))


def _payload_field(row: dict[str, Any], key: str) -> Any:
    try:
        payload = json.loads(row.get("payload") or "{}")
    except (ValueError, TypeError):
        return None
    return payload.get(key) if isinstance(payload, dict) else None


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
                 redeliver_interval: float | None = None,
                 resources: Any = None,
                 missed_grace_s: float | None = None,
                 run_history_limit: int | None = None,
                 tool_grant_mode: str | None = None,
                 enabled: bool | None = None,
                 mission_runner: Any = None,
                 claim_stale_after_s: float | None = None,
                 detached_cap: int | None = None,
                 result_limit: int | None = None,
                 min_tick_s: float | None = None,
                 min_wall_s: float | None = None,
                 min_interval_s: float | None = None,
                 retry_delay_floor_s: float | None = None,
                 max_interval_s: float | None = None,
                 due_batch_size: int | None = None,
                 max_abandoned_workers: int | None = None) -> None:
        # Every cap/floor below is configurable (kwarg, else
        # NM_SCHEDULER_* env, else the historical default).  0 means
        # unlimited / no floor where that is meaningful — no hard cap
        # limits user work: a bound defers or pages work, never drops
        # it, and an explicit 0 lifts it entirely.
        self.claim_stale_after_s = max(0.0, float(
            claim_stale_after_s if claim_stale_after_s is not None
            else _env_float("NM_SCHEDULER_CLAIM_STALE_S",
                            FIRING_CLAIM_STALE_AFTER_S)))
        # Detached threads are BOUNDED by default (load probe
        # 2026-12-12: 40 due detached jobs spawned 40 live threads —
        # the one payload path the OOM gate never covered).  The
        # default is profile-adapted, not a capability cap: excess
        # detached firings defer with retry and run when a slot
        # frees.  An explicit kwarg/env — including 0 = unlimited —
        # always wins.  Resolved after max_concurrent below.
        self._detached_cap_configured = (
            detached_cap if detached_cap is not None
            else (int(_env_float("NM_SCHEDULER_DETACHED_CAP", 0))
                  if os.environ.get("NM_SCHEDULER_DETACHED_CAP")
                  not in (None, "") else None))
        self.detached_cap = max(
            0, int(self._detached_cap_configured or 0))
        #: Due rows materialized per batch in tick/catch-up.  Every
        #: due job still runs in the same tick — pagination bounds
        #: memory, not work.  0 = one unbounded query (explicit).
        self._due_batch_configured = (
            due_batch_size if due_batch_size is not None
            else (int(_env_float("NM_SCHEDULER_DUE_BATCH", 0))
                  if os.environ.get("NM_SCHEDULER_DUE_BATCH")
                  not in (None, "") else None))
        self.due_batch_size = max(
            0, int(self._due_batch_configured or 0))
        self.result_limit = max(0, int(
            result_limit if result_limit is not None
            else _env_float("NM_SCHEDULER_RESULT_LIMIT", 2000)))
        self.min_tick_s = max(0.0, float(
            min_tick_s if min_tick_s is not None
            else _env_float("NM_SCHEDULER_MIN_TICK_S", 5.0)))
        self.min_wall_s = max(0.0, float(
            min_wall_s if min_wall_s is not None
            else _env_float("NM_SCHEDULER_MIN_WALL_S", 10.0)))
        self.min_interval_s = max(0.0, float(
            min_interval_s if min_interval_s is not None
            else _env_float("NM_SCHEDULER_MIN_INTERVAL_S", 10.0)))
        self.retry_delay_floor_s = max(0.0, float(
            retry_delay_floor_s if retry_delay_floor_s is not None
            else _env_float("NM_SCHEDULER_RETRY_DELAY_FLOOR_S", 10.0)))
        #: set_interval ceiling; 0 (default) = unlimited.
        self.max_interval_s = max(0.0, float(
            max_interval_s if max_interval_s is not None
            else _env_float("NM_SCHEDULER_MAX_INTERVAL_S", 0.0)))
        self.context = context
        self.db = getattr(context, "db", None)
        self.notifier = Notifier(context, gateway=gateway)
        self.tick_seconds = max(self.min_tick_s, float(tick_seconds))
        # Departments in parallel (owner, 2026-12-22: queueing
        # everything serially makes the system slow).  The old
        # default of 2 meant due jobs queued behind each other on
        # any real machine.  Default is now generous and CPU-scaled;
        # heavy jobs still defer under resource pressure, overlap
        # policies still govern same-job concurrency, and an
        # explicit kwarg or NM_SCHEDULER_MAX_CONCURRENT always wins.
        if max_concurrent is None and os.environ.get(
                "NM_SCHEDULER_MAX_CONCURRENT", "").strip():
            max_concurrent = int(_env_float(
                "NM_SCHEDULER_MAX_CONCURRENT", 0)) or None
        if max_concurrent is None:
            # Profile-aware (runtune): workstation 24, pc 12, vps 8,
            # termux/mobile 2, embedded 2 (floor) — scaled by the
            # tune's threads and any live sizing envelope.
            max_concurrent = _scheduler_width(context)
        self.max_concurrent = max(1, int(max_concurrent))
        _profile = _profile_name(context)
        if self._detached_cap_configured is None:
            _detached_default = {"termux": 2, "laptop": 4}.get(
                _profile, 8)
            self.detached_cap = max(
                _detached_default, 2 * self.max_concurrent)
        if self._due_batch_configured is None:
            self.due_batch_size = 32 if _profile == "termux" else 128
        #: Default per-execution wall-clock cap (seconds).  Enforced for
        #: real in _execute — a job may override it with run_timeout_s.
        self.wall_seconds = max(self.min_wall_s, float(wall_seconds))
        #: how often the tick loop sweeps the notification redelivery
        #: queue (throttled: one sweep per interval, not per tick).
        self.redeliver_interval = max(0.0, float(
            redeliver_interval if redeliver_interval is not None
            else _env_float("NM_SCHEDULER_REDELIVER_S", 120.0)))
        #: Optional resource advisor (duck-typed: consult() -> dict with
        #: ok/throttled/reasons).  Injected by L7 entry points; heavy jobs
        #: defer (never drop) while it reports pressure.
        self._resources = resources
        #: Grace window: a job this late is merely late, not missed.
        self.missed_grace_s = max(0.0, float(
            missed_grace_s if missed_grace_s is not None
            else _env_float("NM_SCHEDULER_MISSED_GRACE_S",
                            MISSED_GRACE_SECONDS)))
        #: Per-job run-history retention: schedule_runs keeps this many
        #: rows per job (K8s successfulJobsHistoryLimit, but per job).
        #: 0 = unlimited history (never pruned).
        self.run_history_limit = max(0, int(
            run_history_limit if run_history_limit is not None
            else _env_float("NM_SCHEDULER_RUN_HISTORY_LIMIT", 200)))
        # tool_grant_mode / enabled resolution: ctor kwarg > env
        # (NM_SCHEDULER_TOOL_GRANT_MODE / NM_SCHEDULER_ENABLED) >
        # settings.scheduler.* > default (minimal / enabled).  The
        # grant mode used to be constructor-only, so no config could
        # ever reach it; the enabled switch likewise only gated the
        # runtime's start() call, invisibly to health/surfaces.
        _sched_cfg = getattr(getattr(context, "settings", None),
                             "scheduler", None)
        _grant = tool_grant_mode
        if _grant is None:
            _grant = (os.environ.get("NM_SCHEDULER_TOOL_GRANT_MODE")
                      or getattr(_sched_cfg, "tool_grant_mode", None)
                      or DEFAULT_TOOL_GRANT_MODE)
        _grant = str(_grant).strip().lower()
        if _grant not in SCHEDULER_GRANT_MODES:
            _log.warning("scheduler: bad tool_grant_mode %r — using "
                         "'minimal'", _grant)
            _grant = "minimal"
        self.tool_grant_mode = _grant
        if enabled is None:
            _env_enabled = (os.environ.get("NM_SCHEDULER_ENABLED")
                            or "").strip().lower()
            if _env_enabled in ("0", "false", "no", "off"):
                enabled = False
            elif _env_enabled in ("1", "true", "yes", "on"):
                enabled = True
            else:
                enabled = getattr(_sched_cfg, "enabled", True)
        self.enabled = bool(enabled)
        if not self.enabled:
            _log.warning(
                "scheduler DISABLED (scheduler.enabled=0 / "
                "NM_SCHEDULER_ENABLED=0): jobs register and list "
                "normally but NOTHING will fire until it is "
                "re-enabled and the runtime restarted")
        _interval_hours = getattr(_sched_cfg, "interval_hours", None)
        if _interval_hours is not None:
            try:
                if float(_interval_hours) != 6.0:
                    _log.info(
                        "scheduler.interval_hours=%s drives the "
                        "improvement tick cadence (formerly dead; "
                        "autonomy.interval_hours drives the cognitive "
                        "loop)", _interval_hours)
            except (TypeError, ValueError):
                _log.warning("scheduler.interval_hours=%r is not a "
                             "number — improvement tick uses 6h",
                             _interval_hours)
        #: Optional MissionRunner for the tick-time watchdog (H-25):
        #: when set, each tick runs ``health()`` + ``self_heal()`` on
        #: stuck missions. None = no mission watchdog on this tick.
        self.mission_runner = mission_runner
        #: Consecutive tick-query failures + whether the owner was
        #: alerted about them (H-25: transient vs fatal, re-queue/alert).
        self._tick_query_failures = 0
        self._tick_query_alerted = False
        self._ensure_tables()
        self._ensure_blackout_column()
        self._ensure_routine_column()
        self._ensure_run_status_column()
        self._ensure_claim_column()
        self._ensure_origin_columns()
        self._ensure_policy_columns()
        # Crash evidence: attempts left 'running' by a dead process
        # are marked interrupted, never silently lost.
        self._recover_interrupted_attempts()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._running_jobs = 0
        self._lock = threading.Lock()
        #: job id -> runs in flight right now (overlap policies;
        #: a count, so concurrent firings of one job are visible).
        self._active: dict[str, int] = {}
        #: detached runs in flight (counted/visible; bounded by the
        #: profile-adapted detached_cap unless explicitly unlimited).
        self._detached_active = 0
        #: ONE shared priority-lane executor for every dispatch
        #: caller (wave 3): tick, catch-up and manual firings submit
        #: into the same lanes instead of queueing whole batches
        #: behind a semaphore(1) — a slow tick batch no longer makes
        #: a manual/owner firing wait for the entire batch, and
        #: concurrent callers share the max_concurrent bound instead
        #: of each spawning their own pool (probe: 6 callers -> 12
        #: pool threads at max_concurrent=2).  Manual = INTERACTIVE
        #: (jumps queued work), tick = STANDARD, catch-up =
        #: BACKGROUND (never occupies the reserved worker; aging
        #: keeps it from starving).  Re-entrant dispatch from a lane
        #: worker runs inline via _dispatch_local depth, so a job
        #: that itself dispatches cannot deadlock the lanes.
        self._dispatch_executor: Any = None
        self._dispatch_executor_lock = threading.Lock()
        self._dispatch_local = threading.local()
        #: Peak futures submitted-but-unfinished in the last dispatch
        #: (the window bound, observable for health/tests).
        self._dispatch_submitted_peak = 0
        #: loop generation: stop()/start() bump it so a zombie loop
        #: from a previous start can never double-tick.
        self._generation = 0
        self._stopping = False
        #: (job_id, dependency_id) pairs already alerted as deleted.
        self._dep_alerted: set[tuple[str, str]] = set()
        #: jobs whose firing is queued behind an active run
        #: (overlap_policy=queue): a queued firing must not decay
        #: into a missed firing while it waits.
        self._queued_firings: set[str] = set()
        #: per-execution failure/guard state (thread-local: pool
        #: workers must never read each other's classification).
        self._run_local = threading.local()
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
        #: cannot stop different jobs piling them up — and defaults
        #: to 0 = unlimited (2026-12-13 distill stall: the old
        #: default, ``max_concurrent`` = 2, latched the whole
        #: scheduler — two abandoned workers, one of them a distill
        #: tick grinding pure-Python forwards, made EVERY tick fail
        #: with "abandoned worker cap reached ... the box is out of
        #: threads").  The box is now protected the other way: the
        #: in-flight bound still limits running payload threads,
        #: abandoned workers unwind promptly on the abandoned flag
        #: instead of lingering, and a thread that cannot start
        #: defers its own job with backoff — one stuck job can no
        #: longer take down every other job.  An explicit kwarg or
        #: ``NM_SCHEDULER_MAX_ABANDONED_WORKERS`` restores a cap.
        self._payload_in_flight = 0
        self._payload_start_lock = threading.Lock()
        self._max_abandoned_configured = (
            max_abandoned_workers if max_abandoned_workers is not None
            else (int(_env_float("NM_SCHEDULER_MAX_ABANDONED_WORKERS", 0))
                  if os.environ.get("NM_SCHEDULER_MAX_ABANDONED_WORKERS")
                  not in (None, "") else None))
        self._max_total_abandoned = max(
            0, int(self._max_abandoned_configured or 0))
        #: Detail of the most recent guarded-run timeout (stuck call
        #: + outstanding abandoned count), for the failure alert's
        #: reason line.  Set only by _run_payload_guarded on a
        #: timeout; _execute reads it right after the call.
        self._run_local.guard_timeout = None
        #: Classification of the most recent guarded-run failure
        #: (``{"retryable": bool, "category": str}``), for the
        #: classified retry in _execute. Set only by
        #: _run_payload_guarded on a failure; _execute reads it right
        #: after the call. A declared failure is never retryable; a
        #: timeout always is.
        self._run_local.run_failure = None
        #: job id -> consecutive deferrals under resource pressure.
        self._deferrals: dict[str, int] = {}
        #: jitter source for backoff (seedable in tests).
        self._rng = random.Random()
        #: health bookkeeping — the numbers behind ``/schedule health``
        self._started_at: float | None = None
        self._last_tick_at: float | None = None
        self._last_redeliver_at = 0.0
        self._tick_errors = 0
        self._last_tick_error_at: float | None = None
        #: Tick-stall watchdog (wave 16 port from the retired legacy
        #: engine, hang-fix 2026-12-13): the tick waits for its
        #: dispatch pool, so one wedged firing (or a wedged DB read)
        #: can stall the whole loop while ``_last_tick_at`` — set at
        #: tick start — still looks fresh.  ``_tick_started_at`` +
        #: ``_tick_job`` name the in-flight tick; the watchdog thread
        #: stack-dumps + journals it past the threshold.  Detection
        #: only — no job is killed for running long (abandonment
        #: doctrine); the wedge becomes visible instead of silent.
        #: Env NM_SCHEDULER_TICK_STALL_S (legacy
        #: NM_USER_SCHEDULER_TICK_STALL_S honoured), default 300 s,
        #: 0 = off.
        self._tick_started_at: float | None = None
        self._tick_job: str | None = None
        self._tick_stall_reported_at: float | None = None
        self._tick_stall_s = _env_float(
            "NM_SCHEDULER_TICK_STALL_S",
            _env_float("NM_USER_SCHEDULER_TICK_STALL_S", 300.0))
        self._tick_watchdog_thread: threading.Thread | None = None
        self._tick_watchdog_stop = threading.Event()

    # ── per-execution state (thread-local, never shared) ─────────────
    @property
    def _last_run_failure(self) -> dict[str, Any] | None:
        local = self.__dict__.get("_run_local")
        if local is None:
            local = threading.local()
            self.__dict__["_run_local"] = local
        return getattr(local, "run_failure", None)

    @_last_run_failure.setter
    def _last_run_failure(self, value: dict[str, Any] | None) -> None:
        local = self.__dict__.get("_run_local")
        if local is None:
            local = threading.local()
            self.__dict__["_run_local"] = local
        local.run_failure = value

    @property
    def _last_guard_timeout(self) -> dict[str, Any] | None:
        # Instance-level, NOT thread-local (wave 28): the guard runs
        # on a lane worker (run_now submits to the interactive lane),
        # while the alert/caller reads the diagnostic from its own
        # thread — thread-local storage made the histogram + db_lock
        # report invisible (None) to exactly the reader it exists
        # for. It is the LAST timeout by definition; the record
        # carries job_id/job_name so a concurrent overwrite is
        # attributable, never mistaken for another job's report.
        return self.__dict__.get("_guard_timeout_value")

    @_last_guard_timeout.setter
    def _last_guard_timeout(self, value: dict[str, Any] | None) -> None:
        self.__dict__["_guard_timeout_value"] = value

    def _active_inc(self, job_id: str) -> None:
        with self._lock:
            if isinstance(self._active, set):  # test doubles
                self._active.add(job_id)
            else:
                self._active[job_id] = self._active.get(job_id, 0) + 1

    def _active_dec(self, job_id: str) -> None:
        with self._lock:
            if isinstance(self._active, set):
                self._active.discard(job_id)
            elif self._active.get(job_id, 0) <= 1:
                self._active.pop(job_id, None)
            else:
                self._active[job_id] -= 1

    def _reserve_detached_slot(self) -> tuple[bool, int, int]:
        """Atomically reserve one detached-thread slot.

        Returns ``(reserved, active, cap)``.  Check-and-increment is
        one step under ``_lock``: the old shape read the count in
        ``_execute_claimed`` and incremented later in
        ``_execute_detached``, so concurrent pool workers could all
        pass a configured cap.  ``cap == 0`` is the explicit
        unlimited opt-out and always reserves.
        """
        if not hasattr(self, "_lock"):
            self._lock = threading.Lock()
        cap = int(getattr(self, "detached_cap", 0) or 0)
        with self._lock:
            active = int(getattr(self, "_detached_active", 0) or 0)
            if cap > 0 and active >= cap:
                return False, active, cap
            self._detached_active = active + 1
            return True, active + 1, cap

    def _release_detached_slot(self) -> None:
        if not hasattr(self, "_lock"):
            self._lock = threading.Lock()
        with self._lock:
            self._detached_active = max(
                0, int(getattr(self, "_detached_active", 1) or 0) - 1)

    def _truncate_result(self, text: Any) -> str:
        """Stored-result truncation; ``result_limit=0`` = unlimited."""
        out = str(text or "")
        limit = int(getattr(self, "result_limit", 2000) or 0)
        return out[:limit] if limit > 0 else out

    def _ensure_tables(self) -> None:
        """Create ``schedule_jobs`` / ``schedule_runs`` if absent.

        Unification (games-classes slice 2): the canonical engine is
        now the only scheduler, so contexts that never ran the full
        ``db.migrate()`` — a fresh ``:memory:`` DB in a trigger test,
        a hand-built CLI/API context — must still be able to wire a
        job. The retired legacy scheduler created its own tables
        eagerly in ``__init__``; the canonical engine only ever added
        columns/indexes lazily and assumed the migrations had run.
        The DDL below is the migration chain's final column set for
        the two tables (migrations 15/9 + the later ALTERs); the
        ``_ensure_*_column`` helpers still add the newest columns
        (blackout/routine/claim/policy/origin) afterwards, so an
        older migrated DB is untouched (``IF NOT EXISTS`` skips it)
        and a fresh one is complete. Never raises.
        """
        if self.db is None:
            return
        try:
            self.db.execute(
                "CREATE TABLE IF NOT EXISTS schedule_jobs ("
                "id TEXT PRIMARY KEY, "
                "name TEXT NOT NULL DEFAULT '', "
                "kind TEXT NOT NULL DEFAULT '', "
                "spec TEXT NOT NULL DEFAULT '', "
                "payload_kind TEXT NOT NULL DEFAULT '', "
                "payload TEXT NOT NULL DEFAULT '{}', "
                "enabled INTEGER NOT NULL DEFAULT 1, "
                "next_run REAL DEFAULT 0, "
                "last_run REAL DEFAULT 0, "
                "last_result TEXT NOT NULL DEFAULT '', "
                "created_at REAL NOT NULL DEFAULT 0, "
                "updated_at REAL NOT NULL DEFAULT 0, "
                "timezone TEXT NOT NULL DEFAULT '', "
                "depends_on TEXT NOT NULL DEFAULT '', "
                "max_retries INTEGER NOT NULL DEFAULT 0, "
                "retry_delay INTEGER NOT NULL DEFAULT 60, "
                "retry_count INTEGER NOT NULL DEFAULT 0, "
                "detached INTEGER NOT NULL DEFAULT 0, "
                "progress_unit TEXT NOT NULL DEFAULT '', "
                "progress_total REAL NOT NULL DEFAULT 0, "
                "missed_fire_policy TEXT NOT NULL DEFAULT 'fire_now', "
                "overlap_policy TEXT NOT NULL DEFAULT 'concurrent', "
                "backoff TEXT NOT NULL DEFAULT 'exponential', "
                "backoff_max_s REAL NOT NULL DEFAULT 3600, "
                "backoff_jitter REAL NOT NULL DEFAULT 0.25, "
                "run_timeout_s REAL NOT NULL DEFAULT 0, "
                "depends_policy TEXT NOT NULL DEFAULT 'all_ok', "
                "heavy INTEGER NOT NULL DEFAULT 0, "
                "weight REAL NOT NULL DEFAULT 0)")
            self.db.execute(
                "CREATE TABLE IF NOT EXISTS schedule_runs ("
                "id TEXT PRIMARY KEY, "
                "job_id TEXT NOT NULL, "
                "started_at REAL NOT NULL, "
                "finished_at REAL NOT NULL DEFAULT 0, "
                "seconds REAL NOT NULL DEFAULT 0, "
                "ok INTEGER NOT NULL DEFAULT 1, "
                "result TEXT NOT NULL DEFAULT '', "
                "retry_attempt INTEGER NOT NULL DEFAULT 0, "
                "trigger_source TEXT NOT NULL DEFAULT 'tick')")
            self.db.execute(
                "CREATE INDEX IF NOT EXISTS idx_schedule_enabled "
                "ON schedule_jobs(enabled)")
            self.db.execute(
                "CREATE INDEX IF NOT EXISTS idx_schedule_next "
                "ON schedule_jobs(next_run)")
            self.db.execute(
                "CREATE INDEX IF NOT EXISTS idx_schedule_runs_job "
                "ON schedule_runs(job_id, started_at)")
            self.db.execute(
                "CREATE INDEX IF NOT EXISTS idx_schedule_runs_started "
                "ON schedule_runs(started_at)")
        except Exception as exc:  # noqa: BLE001 - best-effort
            _log.debug("scheduler table ensure failed: %s", exc)

    #: Columns added after the original migrations.  Migration v96
    #: carries them properly; this lazy path stays harmless for
    #: databases that predate it (or were built by hand in tests).
    _POLICY_COLUMNS = {
        "schedule_jobs": {
            "alert_on": "TEXT NOT NULL DEFAULT 'exhaustion'",
            "retry_floor": "INTEGER NOT NULL DEFAULT 0",
            "detached_retry": "INTEGER NOT NULL DEFAULT 1",
            "depends_freshness_s": "REAL NOT NULL DEFAULT 0",
            "enable_missed": "TEXT NOT NULL DEFAULT 'recompute'",
            "blackout_oneshot": "TEXT NOT NULL DEFAULT 'defer'",
            "dst_gap": "TEXT NOT NULL DEFAULT 'skip'",
            "rrule_month_end": "TEXT NOT NULL DEFAULT 'clamp'",
        },
        "schedule_runs": {
            "scheduled_for": "REAL NOT NULL DEFAULT 0",
            "idempotency_key": "TEXT NOT NULL DEFAULT ''",
        },
    }

    #: Columns added after the original migrations.  Migration v96
    #: carries them properly; this lazy path stays harmless for
    #: databases that predate it (or were built by hand in tests).
    _POLICY_COLUMNS = {
        "schedule_jobs": {
            "alert_on": "TEXT NOT NULL DEFAULT 'exhaustion'",
            "retry_floor": "INTEGER NOT NULL DEFAULT 0",
            "detached_retry": "INTEGER NOT NULL DEFAULT 1",
            "depends_freshness_s": "REAL NOT NULL DEFAULT 0",
            "enable_missed": "TEXT NOT NULL DEFAULT 'recompute'",
            "blackout_oneshot": "TEXT NOT NULL DEFAULT 'defer'",
            "dst_gap": "TEXT NOT NULL DEFAULT 'skip'",
            "rrule_month_end": "TEXT NOT NULL DEFAULT 'clamp'",
        },
        "schedule_runs": {
            "scheduled_for": "REAL NOT NULL DEFAULT 0",
            "idempotency_key": "TEXT NOT NULL DEFAULT ''",
        },
    }

    def _ensure_policy_columns(self) -> None:
        if self.db is None:
            return
        for table, columns in self._POLICY_COLUMNS.items():
            for column, decl in columns.items():
                try:
                    self.db.execute(
                        f"ALTER TABLE {table} ADD COLUMN {column} {decl}")
                except Exception as exc:  # noqa: BLE001
                    if "duplicate column" not in str(exc).lower():
                        _log.debug("scheduler %s.%s ensure failed: %s",
                                   table, column, exc)
        try:
            self.db.execute(
                "CREATE INDEX IF NOT EXISTS idx_schedule_enabled_next "
                "ON schedule_jobs(enabled, next_run)")
            self.db.execute(
                "CREATE INDEX IF NOT EXISTS idx_schedule_dedupe "
                "ON schedule_jobs(name, kind, spec, payload_kind, "
                "timezone, enabled)")
        except Exception as exc:  # noqa: BLE001
            _log.debug("scheduler index ensure failed: %s", exc)

    def _recover_interrupted_attempts(self) -> int:
        """Mark stale ``running`` attempts interrupted (crash evidence).

        An attempt row is written at execution start; if the process
        died mid-run the row stays ``running``.  On construction,
        rows older than the claim-stale window are marked
        ``interrupted`` — visible in history/health, and excluded
        from dependency gates — instead of silently vanishing.
        Returns how many were recovered.  Never raises.
        """
        if self.db is None:
            return 0
        stale = float(getattr(self, "claim_stale_after_s",
                              FIRING_CLAIM_STALE_AFTER_S) or 0.0)
        cutoff = time.time() - stale if stale > 0 else time.time()
        try:
            with self.db.transaction():
                cur = self.db.execute(
                    "UPDATE schedule_runs SET status = 'interrupted', "
                    "ok = 0, finished_at = ?, result = CASE WHEN "
                    "result = '' THEN 'interrupted: process died "
                    "mid-run (attempt left running)' ELSE result END "
                    "WHERE status = 'running' AND started_at < ?",
                    (time.time(), cutoff))
            return int(getattr(cur, "rowcount", 0) or 0)
        except Exception as exc:  # noqa: BLE001
            _log.debug("scheduler interrupted-attempt recovery "
                       "failed: %s", exc)
            return 0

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

    def _ensure_origin_columns(self) -> None:
        """Lazily add ``schedule_jobs.chat_key`` / ``profile_id``.

        Track B, item 14 (groundwork): a job stamps where it came
        from at creation, so a later data-scoping pass can tell
        whose chat and profile a firing belongs to. Legacy rows keep
        '' (no origin known). Same discipline as the other
        ``_ensure_*`` columns: idempotent, best-effort, never stops
        the scheduler.
        """
        if self.db is None:
            return
        for column in ("chat_key", "profile_id"):
            try:
                self.db.execute(
                    f"ALTER TABLE schedule_jobs ADD COLUMN {column} "
                    "TEXT NOT NULL DEFAULT ''")
            except Exception as exc:  # noqa: BLE001
                if "duplicate column" not in str(exc).lower():
                    _log.debug("scheduler origin column %s ensure failed: %s",
                               column, exc)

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
    def grant_for_tool(self, tool: str,
                       args: dict[str, Any] | None = None) -> CapabilitySet:
        """The grant a scheduled call of ``tool`` runs with.

        ``"minimal"`` (default): exactly the call's effective
        capability — the per-action narrowed capability when the
        tool declares ``action_capabilities`` (wave-23 contract:
        a scheduled ``trendops propose`` runs on fs.write, not the
        declared net.download maximum), else the declared
        capability, looked up live in the registry — a named, minimal
        grant, never ``all()``. Unknown / capability-less / ``"owner"``
        / ``"none"`` tools get ``CapabilitySet.none()`` (deny-closed).
        A declared capability outside ``Capability.ALL`` (``finance``,
        ``network``, … — tools extend the namespace, see
        ``core/policy.py``) is still granted exactly: gating it to
        ``none()`` would make every scheduled finance job fail at
        fire time with "actor lacks 'finance'". ``"all"``:
        the legacy full grant, only when explicitly configured.
        NOTE: a capability-less tool is ungated inside the registry
        itself (``registry.py`` checks only ``if spec.capability``) —
        the grant cannot gate what the registry never checks; that
        registry change is listed in the worker report.
        """
        if getattr(self, "tool_grant_mode", "minimal") == "all":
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
        cap = ""
        if spec is not None:
            capability_for = getattr(spec, "capability_for", None)
            if callable(capability_for):
                try:
                    cap = str(capability_for(args or {}) or "").strip()
                except Exception:  # noqa: BLE001 - deny-closed below
                    cap = ""
            if not cap:
                cap = str(getattr(spec, "capability", "") or "").strip()
        if cap and cap not in ("owner", "none"):
            return CapabilitySet.of(cap)
        return CapabilitySet.none()

    def grant_for_command(self) -> CapabilitySet:
        """Grant for a scheduled shell command (via the ``shell_run`` tool)."""
        grant = self.grant_for_tool("shell_run")
        if grant == CapabilitySet.none() and getattr(
                self, "tool_grant_mode", "minimal") == "minimal":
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
    def _claim_job(self, job_id: str, *, now: float | None = None,
                   concurrent: bool = False) -> str | None:
        """Atomically claim ``job_id`` for this tick's firing.

        ``UPDATE ... WHERE firing_claim IS NULL OR '' OR stale`` — two
        processes (CLI + bot, two bot workers) cannot both claim the
        same firing.  Returns the claim token, or None when another
        (live) driver holds the claim.  A claim whose timestamp is
        older than ``claim_stale_after_s`` (configurable, default
        300s; 0 = never stale) may be stolen.

        Fail CLOSED: a claim-acquisition error returns None (no
        token, no execution) — the old fail-open path let a broken
        claim column double-fire every job.  ``concurrent=True``
        (overlap_policy=concurrent) never blocks: when another
        firing holds the claim this firing proceeds under a
        synthetic ``concurrent:`` token that owns no row state, so
        its completion cannot overwrite the claim holder's schedule
        (the schedule was already advanced at claim time).
        """
        if self.db is None:
            return new_id("claim")
        token = new_id("claim")
        at = now if now is not None else time.time()
        claim = f"{token}:{at:.3f}"
        stale = float(getattr(self, "claim_stale_after_s",
                              FIRING_CLAIM_STALE_AFTER_S) or 0.0)
        try:
            if stale > 0:
                cur = self.db.execute(
                    "UPDATE schedule_jobs SET firing_claim = ? "
                    "WHERE id = ? AND (firing_claim IS NULL OR "
                    "firing_claim = '' OR CAST(substr(firing_claim, "
                    "instr(firing_claim, ':') + 1) AS REAL) < ?)",
                    (claim, job_id, at - stale))
            else:
                cur = self.db.execute(
                    "UPDATE schedule_jobs SET firing_claim = ? "
                    "WHERE id = ? AND (firing_claim IS NULL OR "
                    "firing_claim = '')",
                    (claim, job_id))
        except Exception as exc:  # noqa: BLE001 - fail closed
            _log.warning("scheduler claim failed for %s (%s) — "
                         "failing closed, firing skipped", job_id, exc)
            record_failure("scheduler.claim", exc)
            return f"concurrent:{token}" if concurrent else None
        try:
            rowcount = int(getattr(cur, "rowcount", 1))
        except (TypeError, ValueError):
            rowcount = 1
        if rowcount == 1:
            return token
        if concurrent:
            return f"concurrent:{token}"
        return None

    def _renew_claim(self, job_id: str, token: str | None) -> bool:
        """Lease renewal: restamp our claim so a long guarded run
        (> claim_stale_after_s) is not stolen mid-flight.  Only the
        holder can renew (fenced by token).  Never raises."""
        if self.db is None or not token or token.startswith("concurrent:"):
            return False
        try:
            cur = self.db.execute(
                "UPDATE schedule_jobs SET firing_claim = ? WHERE id = ? "
                "AND firing_claim LIKE ?",
                (f"{token}:{time.time():.3f}", job_id, f"{token}:%"))
            return int(getattr(cur, "rowcount", 0) or 0) == 1
        except Exception as exc:  # noqa: BLE001
            _log.debug("scheduler claim renewal failed for %s: %s",
                       job_id, exc)
            return False

    def _release_claim(self, job_id: str, token: str | None) -> None:
        """Release a firing claim — only if it is still ours."""
        if self.db is None or not token or token.startswith("concurrent:"):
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
        self._tick_errors = getattr(self, "_tick_errors", 0) + 1
        self._tick_query_failures = getattr(self, "_tick_query_failures", 0) + 1
        kind = self._classify_tick_error(exc)
        record_failure("scheduler.tick_query", exc)
        _log.error("scheduler tick query failed (%s, streak %d): %s",
                   kind, self._tick_query_failures, exc)
        if self._tick_query_failures >= 3 and not getattr(self, "_tick_query_alerted", False):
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
        advisor = getattr(self, "_resources", None)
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
        alert_on: str = "exhaustion",
        retry_floor: int = 0,
        detached_retry: bool = True,
        depends_freshness_s: float = 0.0,
        enable_missed: str = "recompute",
        blackout_oneshot: str = "defer",
        dst_gap: str = "skip",
        rrule_month_end: str = "clamp",
        on_reregister: str = "update",
        chat_key: str = "",
        profile_id: str = "",
    ) -> dict[str, Any]:
        if self.db is None:
            raise RuntimeError("scheduler needs a database context")
        kind, detail = parse_schedule_spec(
            spec, min_interval_s=getattr(self, "min_interval_s", None))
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
        retry_delay = max(
            float(getattr(self, "retry_delay_floor_s", 10.0) or 0.0),
            float(retry_delay))
        alert_on = (alert_on or "exhaustion").strip().lower()
        if alert_on not in ALERT_POLICIES:
            raise ValueError(
                f"alert_on must be one of {sorted(ALERT_POLICIES)}, "
                f"got {alert_on!r}")
        retry_floor = max(0, int(retry_floor or 0))
        depends_freshness_s = max(0.0, float(depends_freshness_s or 0.0))
        enable_missed = (enable_missed or "recompute").strip().lower()
        if enable_missed not in ENABLE_MISSED_POLICIES:
            raise ValueError(
                f"enable_missed must be one of "
                f"{sorted(ENABLE_MISSED_POLICIES)}, got {enable_missed!r}")
        blackout_oneshot = (blackout_oneshot or "defer").strip().lower()
        if blackout_oneshot not in BLACKOUT_ONESHOT_POLICIES:
            raise ValueError(
                f"blackout_oneshot must be one of "
                f"{sorted(BLACKOUT_ONESHOT_POLICIES)}, "
                f"got {blackout_oneshot!r}")
        dst_gap = (dst_gap or "skip").strip().lower()
        if dst_gap not in DST_GAP_POLICIES:
            raise ValueError(
                f"dst_gap must be one of {sorted(DST_GAP_POLICIES)}, "
                f"got {dst_gap!r}")
        rrule_month_end = (rrule_month_end or "clamp").strip().lower()
        if rrule_month_end not in ("clamp", "skip"):
            raise ValueError(
                f"rrule_month_end must be 'clamp' or 'skip', "
                f"got {rrule_month_end!r}")
        on_reregister = (on_reregister or "update").strip().lower()
        if on_reregister not in REREGISTER_POLICIES:
            raise ValueError(
                f"on_reregister must be one of "
                f"{sorted(REREGISTER_POLICIES)}, got {on_reregister!r}")
        backoff = (backoff or "exponential").strip().lower()
        if backoff not in BACKOFF_STRATEGIES:
            raise ValueError(
                f"backoff must be one of {sorted(BACKOFF_STRATEGIES)}, "
                f"got {backoff!r}")
        # 0 = no backoff cap (unlimited); negative is nonsense.
        backoff_max_s = float(backoff_max_s or 0.0)
        if backoff_max_s < 0:
            raise ValueError("backoff_max_s must be >= 0 (0 = no cap)")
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
                raise CronTimezoneError(f"unknown timezone: {timezone!r}") from None
        elif kind == "daily":
            # spec like "daily 22:00 America/New_York" embeds the tz in detail
            _, embedded_tz = _split_daily_detail(str(detail))
            timezone = embedded_tz
        # Origin stamp (Track B, item 14): where the job came from.
        # Empty means "no origin known" (legacy / system jobs).
        origin_chat_key = (chat_key or "").strip()
        origin_profile_id = (profile_id or "").strip()
        now = time.time()
        if kind == "at" and detail <= now:
            raise ValueError("one-shot time is in the past")
        next_run = self._initial_next_run(
            kind, detail, now, timezone, dst_gap=dst_gap,
            rrule_month_end=rrule_month_end)
        if next_run is None:
            raise ValueError("schedule yields no future occurrences")
        if start_jitter_s > 0 and kind != "at":
            # systemd RandomizedDelaySec: spread the first firing so jobs
            # created together don't thundering-herd the first tick.
            next_run += self._rng.uniform(0, start_jitter_s)
        if blackout:
            # The first firing never lands on a blackout day (wave 16:
            # add() previously stored it there and only the tick
            # skipped it, so next_run lied about when work would run).
            probe = {"kind": kind, "spec": str(detail),
                     "timezone": timezone,
                     "blackout_dates": json.dumps(blackout),
                     "created_at": now,
                     "rrule_month_end": rrule_month_end,
                     "dst_gap": dst_gap}
            adjusted = self._next_non_blackout(probe, next_run)
            if adjusted is not None:
                next_run = adjusted
        job_id = new_id()
        # store the detail; for daily keep "HH:MM [tz]" so the tz survives
        if kind == "every":
            # Preserve fractional intervals (10.5s stays 10.5, not 10).
            spec_str = (f"{float(detail):.10f}".rstrip("0").rstrip(".")
                        if float(detail) % 1 else str(int(detail)))
        elif kind == "daily" and timezone and " " not in str(detail):
            spec_str = f"{detail} {timezone}"
        else:
            spec_str = str(detail)
        # Idempotency guard: an exact replay — same name, kind, spec,
        # payload (canonical JSON, so key order never mints a
        # duplicate) and timezone as an enabled job — returns that
        # job instead of inserting a duplicate.  ``on_reregister``
        # decides what happens to the policies: ``update`` (default:
        # the registrar's current policies take effect — a job
        # registered months ago must not keep stale policies
        # forever), ``keep`` (first registration wins), or ``error``.
        # Distinct jobs that merely share a name are untouched.
        # Check-then-insert runs in one transaction.
        job_name = (name or "").strip() or "job"
        canonical_payload = _canonical_json(payload)
        policy_values = (
            canonical_payload, timezone, json.dumps(canonical_deps),
            depends_policy, max_retries, retry_delay, backoff,
            backoff_max_s, backoff_jitter, missed_fire_policy,
            overlap_policy, run_timeout_s, 1 if heavy else 0,
            float(weight or 0.0), json.dumps(blackout),
            1 if routine_flag else 0, 1 if detached else 0,
            str(progress_unit or "").strip(),
            max(0.0, float(progress_total or 0.0)),
            alert_on, retry_floor, 1 if detached_retry else 0,
            depends_freshness_s, enable_missed, blackout_oneshot,
            dst_gap, rrule_month_end)
        with self.db.transaction():
            candidates = self.db.query(
                "SELECT * FROM schedule_jobs WHERE name = ? AND kind = ? "
                "AND spec = ? AND payload_kind = ? AND timezone = ? "
                "AND enabled = 1",
                (job_name, kind, spec_str, payload_kind, timezone))
            existing = None
            for cand in candidates or []:
                try:
                    cand_payload = json.loads(cand.get("payload") or "{}")
                except (ValueError, TypeError):
                    continue
                if _canonical_json(cand_payload) == canonical_payload:
                    existing = cand
                    break
            if existing:
                if on_reregister == "error":
                    raise ValueError(
                        f"job {job_name!r} already registered "
                        f"({existing['id']})")
                if on_reregister == "update":
                    self.db.execute(
                        "UPDATE schedule_jobs SET payload = ?, "
                        "timezone = ?, depends_on = ?, "
                        "depends_policy = ?, max_retries = ?, "
                        "retry_delay = ?, backoff = ?, "
                        "backoff_max_s = ?, backoff_jitter = ?, "
                        "missed_fire_policy = ?, overlap_policy = ?, "
                        "run_timeout_s = ?, heavy = ?, weight = ?, "
                        "blackout_dates = ?, routine = ?, detached = ?, "
                        "progress_unit = ?, progress_total = ?, "
                        "alert_on = ?, retry_floor = ?, "
                        "detached_retry = ?, depends_freshness_s = ?, "
                        "enable_missed = ?, blackout_oneshot = ?, "
                        "dst_gap = ?, rrule_month_end = ?, "
                        "chat_key = ?, profile_id = ?, "
                        "updated_at = ? WHERE id = ?",
                        (*policy_values, origin_chat_key,
                         origin_profile_id, now, existing["id"]))
                return {"id": existing["id"], "name": job_name,
                        "kind": kind, "next_run": existing["next_run"],
                        "deduped": True,
                        "updated": on_reregister == "update"}
            self.db.execute(
                "INSERT INTO schedule_jobs (id, name, kind, spec, payload_kind, payload, "
                "enabled, next_run, last_run, last_result, created_at, updated_at, "
                "timezone, depends_on, depends_policy, max_retries, retry_delay, "
                "retry_count, backoff, backoff_max_s, backoff_jitter, "
                "missed_fire_policy, overlap_policy, run_timeout_s, heavy, weight, "
                "blackout_dates, routine, detached, progress_unit, progress_total, "
                "alert_on, retry_floor, detached_retry, depends_freshness_s, "
                "enable_missed, blackout_oneshot, dst_gap, rrule_month_end, "
                "chat_key, profile_id) "
                "VALUES (?, ?, ?, ?, ?, ?, 1, ?, NULL, '', ?, ?, ?, ?, ?, ?, ?, "
                "0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    job_id, job_name, kind, spec_str,
                    payload_kind, canonical_payload,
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
                    alert_on, retry_floor,
                    1 if detached_retry else 0, depends_freshness_s,
                    enable_missed, blackout_oneshot, dst_gap,
                    rrule_month_end,
                    origin_chat_key, origin_profile_id,
                ),
            )
        self._ledger("schedule", job_id,
                     f"scheduled {name!r} ({kind} {spec_str})",
                     metadata={"kind": kind, "spec": spec_str,
                               "payload_kind": payload_kind})
        return {"id": job_id, "name": (name or "").strip() or "job", "kind": kind,
                "next_run": next_run, "chat_key": origin_chat_key,
                "profile_id": origin_profile_id}

    # ── canonical registrar upsert ───────────────────────────────────
    #: Policy fields ensure_job accepts (mirrors add()'s kwargs).
    _ENSURE_POLICIES = frozenset({
        "timezone", "depends_on", "depends_policy", "max_retries",
        "retry_delay", "backoff", "backoff_max_s", "backoff_jitter",
        "missed_fire_policy", "overlap_policy", "run_timeout_s",
        "heavy", "weight", "blackout_dates", "start_jitter_s",
        "routine", "detached", "progress_unit", "progress_total",
        "alert_on", "retry_floor", "detached_retry",
        "depends_freshness_s", "enable_missed", "blackout_oneshot",
        "dst_gap", "rrule_month_end", "enabled",
        "chat_key", "profile_id"})

    def ensure_job(self, name: str, spec: str, payload_kind: str,
                   payload: dict[str, Any], *,
                   owned_fields: Any = None,
                   preserve_fields: Any = None,
                   **policies: Any) -> dict[str, Any]:
        """Upsert a registrar job by name — the canonical boot seam.

        Returns ``{id, name, kind, next_run, status, changed,
        already_scheduled, enabled}`` with status
        ``created|updated|unchanged``.

        Semantics (the registrar-churn root fix):

        * Spec equivalence is canonical (kind+detail+tz parsed on
          both sides), so ``every 5m`` == stored ``300`` ==
          formatted ``every 300s``; ``daily 09:00`` == ``09:00``;
          ``0 3 * * *`` == ``cron 0 3 * * *``.  An unchanged spec
          never touches ``next_run`` phase, ``last_run``/history or
          ``retry_count``.
        * A changed spec/payload/policy updates the SAME row in
          place (id + run history survive); a spec change recomputes
          ``next_run`` on the new grid.
        * User state survives: ``enabled`` (a disabled job stays
          disabled across boots), ``routine``, ``blackout_dates``
          and ``overlap_policy`` edits are preserved unless the
          registrar explicitly owns them via ``owned_fields``.
          Policies passed but not owned apply only at creation.
          ``preserve_fields`` subtracts from ownership.
        * Duplicate names: the row whose payload tool matches (else
          the earliest) is the registrar's row; distinct same-name
          jobs are untouched.
        """
        if self.db is None:
            raise RuntimeError("scheduler needs a database context")
        unknown = sorted(set(policies) - self._ENSURE_POLICIES)
        if unknown:
            raise ValueError(
                f"unknown ensure_job policie(s): {', '.join(unknown)}")
        job_name = (name or "").strip() or "job"
        kind, detail = parse_schedule_spec(
            spec, min_interval_s=getattr(self, "min_interval_s", None))
        timezone = str(policies.get("timezone") or "").strip()
        if timezone:
            try:
                ZoneInfo(timezone)
            except ZoneInfoNotFoundError:
                raise CronTimezoneError(f"unknown timezone: {timezone!r}") from None
        elif kind == "daily":
            _, timezone = _split_daily_detail(str(detail))
        want = canonical_spec(spec, timezone=timezone)
        with self.db.transaction():
            rows = self.db.query(
                "SELECT * FROM schedule_jobs WHERE name = ? "
                "ORDER BY created_at ASC", (job_name,)) or []
            row = None
            for cand in rows:
                try:
                    cand_payload = json.loads(cand.get("payload") or "{}")
                except (ValueError, TypeError):
                    cand_payload = {}
                if (cand.get("payload_kind") == payload_kind
                        and _canonical_json(cand_payload)
                        == _canonical_json(payload)):
                    row = cand
                    break
            if row is None and rows:
                # Prefer a same-tool row (payload args may have
                # drifted in code); else the earliest row.
                want_tool = str((payload or {}).get("tool") or "")
                for cand in rows:
                    try:
                        cand_payload = json.loads(
                            cand.get("payload") or "{}")
                    except (ValueError, TypeError):
                        continue
                    if want_tool and str(
                            cand_payload.get("tool") or "") == want_tool:
                        row = cand
                        break
                if row is None:
                    row = rows[0]
            if row is None:
                create_policies = {
                    k: v for k, v in policies.items() if k != "enabled"}
                job = self.add(job_name, spec, payload_kind, payload,
                               **create_policies)
                if policies.get("enabled") is False:
                    self.set_enabled(job["id"], enabled=False)
                return {**job, "status": "created", "changed": [],
                        "already_scheduled": False, "scheduled": True,
                        "enabled": policies.get("enabled") is not False}
            # Ownership: spec+payload always; passed policies except
            # user-preserved ones, unless explicitly owned/preserved.
            if owned_fields is not None:
                owned = set(owned_fields)
            else:
                owned = set(policies) - set(USER_PRESERVED_FIELDS)
            owned -= set(preserve_fields or ())
            sets: dict[str, Any] = {}
            changed: list[str] = []
            have = canonical_spec(
                row.get("spec"), kind=str(row.get("kind") or ""),
                timezone=str(row.get("timezone") or ""))
            spec_changed = have != want
            if spec_changed:
                now = time.time()
                if kind == "at" and float(detail) <= now:
                    raise ValueError("one-shot time is in the past")
                nxt = self._initial_next_run(
                    kind, detail, now, timezone,
                    dst_gap=str(policies.get(
                        "dst_gap", row.get("dst_gap") or "skip")),
                    rrule_month_end=str(policies.get(
                        "rrule_month_end",
                        row.get("rrule_month_end") or "clamp")))
                if nxt is None:
                    raise ValueError(
                        "schedule yields no future occurrences")
                if kind == "every":
                    spec_str = (f"{float(detail):.10f}".rstrip("0")
                                .rstrip(".") if float(detail) % 1
                                else str(int(detail)))
                elif kind == "daily" and timezone \
                        and " " not in str(detail):
                    spec_str = f"{detail} {timezone}"
                else:
                    spec_str = str(detail)
                sets.update(kind=kind, spec=spec_str, next_run=nxt,
                            retry_count=0)
                changed.append("spec")
            if ("timezone" in owned or spec_changed) and \
                    str(row.get("timezone") or "") != timezone:
                sets["timezone"] = timezone
                if "timezone" not in changed:
                    changed.append("timezone")
            try:
                cur_payload = json.loads(row.get("payload") or "{}")
            except (ValueError, TypeError):
                cur_payload = {}
            if (row.get("payload_kind") != payload_kind
                    or _canonical_json(cur_payload)
                    != _canonical_json(payload)):
                sets["payload_kind"] = payload_kind
                sets["payload"] = _canonical_json(payload)
                changed.append("payload")
            for key in sorted(owned & set(policies)):
                if key in ("timezone", "start_jitter_s"):
                    continue
                value = self._ensure_policy_value(key, policies[key])
                cur = row.get(key)
                if not self._ensure_values_equal(key, cur, value):
                    sets[key] = value
                    changed.append(key)
            if not sets:
                return {"id": row["id"], "name": job_name,
                        "kind": row.get("kind"),
                        "next_run": row.get("next_run"),
                        "status": "unchanged", "changed": [],
                        "already_scheduled": True, "scheduled": False,
                        "enabled": bool(row.get("enabled"))}
            sets["updated_at"] = time.time()
            cols = ", ".join(f"{k} = ?" for k in sets)
            self.db.execute(
                f"UPDATE schedule_jobs SET {cols} WHERE id = ?",
                (*sets.values(), row["id"]))
            fresh = self._find(row["id"]) or row
            return {"id": row["id"], "name": job_name,
                    "kind": fresh.get("kind"),
                    "next_run": fresh.get("next_run"),
                    "status": "updated", "changed": changed,
                    "already_scheduled": True, "scheduled": False,
                    "enabled": bool(fresh.get("enabled"))}

    def _ensure_policy_value(self, key: str, value: Any) -> Any:
        """Normalize a policy to its stored column value (validated
        the same way add()/update_job validate)."""
        enum_fields = {
            "depends_policy": DEPENDS_POLICIES,
            "backoff": BACKOFF_STRATEGIES,
            "missed_fire_policy": MISSED_FIRE_POLICIES,
            "overlap_policy": OVERLAP_POLICIES,
            "alert_on": ALERT_POLICIES,
            "enable_missed": ENABLE_MISSED_POLICIES,
            "blackout_oneshot": BLACKOUT_ONESHOT_POLICIES,
            "dst_gap": DST_GAP_POLICIES,
            "rrule_month_end": frozenset({"clamp", "skip"}),
        }
        if key in enum_fields:
            v = str(value or "").strip().lower()
            if v not in enum_fields[key]:
                raise ValueError(
                    f"{key} must be one of {sorted(enum_fields[key])}, "
                    f"got {value!r}")
            return v
        if key in ("heavy", "routine", "detached", "detached_retry",
                   "enabled"):
            return 1 if value else 0
        if key in ("max_retries", "retry_floor"):
            return max(0, int(value))
        if key in ("retry_delay", "backoff_max_s", "backoff_jitter",
                   "run_timeout_s", "weight", "depends_freshness_s",
                   "progress_total"):
            v = float(value or 0.0)
            if v < 0:
                raise ValueError(f"{key} must be >= 0 (0 = unlimited/off)")
            if key == "retry_delay":
                v = max(float(getattr(self, "retry_delay_floor_s", 0.0)
                              or 0.0), v)
            if key == "backoff_jitter":
                v = min(0.9, v)
            return v
        if key == "blackout_dates":
            return json.dumps(_parse_blackout_dates(value))
        if key == "depends_on":
            deps = []
            for dep in _parse_depends(value):
                dep_row = self._find(dep)
                if dep_row is None:
                    raise ValueError(f"depends_on: no job {dep!r}")
                deps.append(dep_row["id"])
            return json.dumps(deps)
        if key == "progress_unit":
            return str(value or "").strip()
        return value

    @staticmethod
    def _ensure_values_equal(key: str, cur: Any, value: Any) -> bool:
        if key in ("blackout_dates", "depends_on"):
            try:
                cur_list = json.loads(cur or "[]")
            except (ValueError, TypeError):
                cur_list = []
            try:
                want_list = json.loads(value or "[]")
            except (ValueError, TypeError):
                want_list = []
            return list(cur_list) == list(want_list)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            try:
                return float(cur or 0) == float(value)
            except (TypeError, ValueError):
                return False
        return str(cur or "") == str(value or "")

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
            try:
                jobs.append(self._format_job(row))
            except Exception as exc:  # noqa: BLE001 - one corrupt row
                # (e.g. an unparseable every spec) must not crash the
                # whole listing; surface it as a broken row instead.
                record_failure("scheduler.list_jobs_row", exc)
                jobs.append({
                    "id": row.get("id"), "name": row.get("name", ""),
                    "kind": row.get("kind", ""),
                    "spec": str(row.get("spec") or ""),
                    "payload_kind": row.get("payload_kind", ""),
                    "enabled": bool(row.get("enabled")),
                    "next_run": row.get("next_run"),
                    "next_run_iso": None,
                    "last_run": row.get("last_run"),
                    "last_result": f"corrupt job row: {exc}",
                    "corrupt": True,
                })
        return jobs

    def remove(self, ref: str) -> bool:
        row = self._find(ref)
        if not row:
            return False
        with self.db.transaction():
            self.db.execute("DELETE FROM schedule_jobs WHERE id = ?", (row["id"],))
        # In-memory registries must not outlive the job row: a queued
        # firing / deferral / alert-once pair / empty abandoned entry
        # for a deleted job is pure growth.  Live abandoned workers
        # keep their entry (the ghost gate still needs them).
        job_id = str(row["id"])
        if hasattr(self, "_queued_firings"):
            self._queued_firings.discard(job_id)
        if hasattr(self, "_deferrals"):
            self._deferrals.pop(job_id, None)
        if hasattr(self, "_dep_alerted"):
            self._dep_alerted = {
                pair for pair in self._dep_alerted if pair[0] != job_id}
        if hasattr(self, "_abandoned") \
                and not self._abandoned.get(job_id):
            self._abandoned.pop(job_id, None)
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
        seconds = float(seconds)
        floor = float(getattr(self, "min_interval_s", 10.0) or 0.0)
        ceiling = float(getattr(self, "max_interval_s", 0.0) or 0.0)
        if seconds <= 0 or (floor > 0 and seconds < floor):
            raise ValueError(
                f"interval must be at least {floor:g} seconds "
                "(min_interval_s=0 lifts this)")
        if ceiling > 0:
            seconds = min(ceiling, seconds)
        now = time.time()
        spec_str = (f"{seconds:.10f}".rstrip("0").rstrip(".")
                    if seconds % 1 else str(int(seconds)))
        with self.db.transaction():
            self.db.execute(
                "UPDATE schedule_jobs SET spec=?, next_run=?, updated_at=? "
                "WHERE id=?",
                (spec_str, now + seconds, now, row["id"]))
        return self._find(ref)

    def set_enabled(self, ref: str, enabled: bool,
                    enable_missed: str | None = None) -> dict[str, Any]:
        """Enable/disable a job.

        Enabling a job whose ``next_run`` is stale (or missing)
        follows ``enable_missed`` (per-call, else the job's stored
        policy, default ``recompute``): ``recompute`` lands the next
        firing on the schedule's future grid instead of firing
        immediately for a long-past slot; ``fire_now`` makes it due
        now; ``missed_policy`` leaves the stale time so the tick's
        missed-fire policy decides.  A one-shot already in the past
        under ``recompute`` stays due (it has no future grid) unless
        blackout deferral applies at tick time.
        """
        row = self._find(ref)
        if not row:
            raise LookupError(f"no job {ref!r}")
        now = time.time()
        next_run = row.get("next_run")
        if enabled:
            policy = (enable_missed or row.get("enable_missed")
                      or "recompute").strip().lower()
            if policy not in ENABLE_MISSED_POLICIES:
                raise ValueError(
                    f"enable_missed must be one of "
                    f"{sorted(ENABLE_MISSED_POLICIES)}, got {policy!r}")
            stale = next_run is None or float(next_run or 0) <= now
            if stale and policy == "fire_now":
                next_run = now
            elif stale and policy == "recompute" \
                    and row.get("kind") != "at":
                try:
                    recomputed, still = self._next_after_run(row, now)
                except Exception as exc:  # noqa: BLE001
                    record_failure("scheduler.enable_recompute", exc)
                    recomputed, still = None, True
                if recomputed is not None:
                    next_run = recomputed
                elif not still:
                    next_run = None
        with self.db.transaction():
            self.db.execute(
                "UPDATE schedule_jobs SET enabled = ?, next_run = ?, "
                "updated_at = ? WHERE id = ?",
                (1 if enabled else 0, next_run, now, row["id"]),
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

    # ── surfaces: pagination / explain / preview / update / revive ──
    def get_job(self, ref: str) -> dict[str, Any] | None:
        row = self._find(ref)
        return self._format_job(row) if row else None

    def list_page(self, *, page: int = 1, per_page: int = 15,
                  filter_text: str = "", state: str = "all") -> dict[str, Any]:
        """One page of jobs + totals. ``per_page=0`` = all (unlimited,
        user-configurable page size; no hard cap). ``state``:
        all|enabled|disabled|failed|overdue|routine|heavy.
        ``filter_text`` matches name/kind/spec/payload_kind/id."""
        jobs = self.list_jobs()
        now = time.time()
        state = (state or "all").strip().lower()
        if state not in {"all", "enabled", "disabled", "failed",
                         "overdue", "routine", "heavy"}:
            raise ValueError(f"unknown list state {state!r} — want "
                             "all|enabled|disabled|failed|overdue|routine|heavy")
        def _keep(j: dict[str, Any]) -> bool:
            if state == "enabled" and not j.get("enabled"):
                return False
            if state == "disabled" and j.get("enabled"):
                return False
            if state == "failed" and not (
                    str(j.get("last_result") or "").startswith("job failed")
                    or j.get("retry_count")):
                return False
            if state == "overdue" and not (
                    j.get("enabled") and j.get("next_run")
                    and float(j["next_run"]) <= now):
                return False
            if state == "routine" and not j.get("routine"):
                return False
            if state == "heavy" and not j.get("heavy"):
                return False
            if filter_text:
                hay = " ".join(str(j.get(k) or "") for k in
                               ("name", "kind", "spec", "payload_kind", "id"))
                if filter_text.lower() not in hay.lower():
                    return False
            return True
        matched = [j for j in jobs if _keep(j)]
        total, matched_n = len(jobs), len(matched)
        per_page = int(per_page)
        if per_page < 0:
            raise ValueError("per_page must be >= 0 (0 = all)")
        if per_page == 0:
            return {"jobs": matched, "total": total, "matched": matched_n,
                    "page": 1, "pages": 1, "per_page": 0,
                    "filter": filter_text, "state": state}
        pages = max(1, -(-matched_n // per_page))
        page = min(max(1, int(page)), pages)
        start = (page - 1) * per_page
        return {"jobs": matched[start:start + per_page], "total": total,
                "matched": matched_n, "page": page, "pages": pages,
                "per_page": per_page, "filter": filter_text, "state": state}

    def pause(self, ref: str) -> dict[str, Any]:
        """Pause = disable while preserving next_run, so resume can
        honour the stored enable_missed policy. Distinct verb from
        disable (same stored state today; pause/resume is the
        temporary-stop pair, enable/disable the on/off pair)."""
        return self.set_enabled(ref, enabled=False)

    def resume(self, ref: str,
               enable_missed: str | None = None) -> dict[str, Any]:
        return self.set_enabled(ref, enabled=True,
                                enable_missed=enable_missed)

    def update_job(self, ref: str, **fields: Any) -> dict[str, Any]:
        """Edit a job's policies (and optionally its spec) in place.

        Every policy ``add()`` accepts is editable here; unknown
        fields and invalid policy values are refused by name, nothing
        is silently dropped. ``spec`` re-parses and recomputes
        next_run on the new grid."""
        row = self._find(ref)
        if not row:
            raise LookupError(f"no job {ref!r}")
        if not fields:
            raise ValueError("update needs at least one field")
        enum_fields = {
            "depends_policy": DEPENDS_POLICIES, "backoff": BACKOFF_STRATEGIES,
            "missed_fire_policy": MISSED_FIRE_POLICIES,
            "overlap_policy": OVERLAP_POLICIES, "alert_on": ALERT_POLICIES,
            "enable_missed": ENABLE_MISSED_POLICIES,
            "blackout_oneshot": BLACKOUT_ONESHOT_POLICIES,
            "dst_gap": DST_GAP_POLICIES,
        }
        int_fields = {"max_retries", "retry_floor"}
        float_fields = {"retry_delay", "backoff_max_s", "backoff_jitter",
                        "run_timeout_s", "weight", "depends_freshness_s"}
        bool_fields = {"heavy", "routine", "detached", "detached_retry"}
        # routine authority lives in the payload (routine_authority
        # reads it there); editable here so chat/CLI update can set
        # mode/path-scope/ttl without a registrar re-registration.
        payload_fields = {"routine_mode", "routine_path_scope",
                          "routine_ttl_s", "routine_max_uses"}
        allowed = (set(enum_fields) | int_fields | float_fields
                   | bool_fields | payload_fields
                   | {"spec", "timezone", "depends_on",
                      "blackout_dates", "rrule_month_end", "name"})
        unknown = sorted(set(fields) - allowed)
        if unknown:
            raise ValueError(f"unknown update field(s): {', '.join(unknown)} "
                             f"— editable: {', '.join(sorted(allowed))}")
        sets: dict[str, Any] = {}
        for key, value in fields.items():
            if key in enum_fields:
                v = str(value or "").strip().lower()
                if v not in enum_fields[key]:
                    raise ValueError(f"{key} must be one of "
                                     f"{sorted(enum_fields[key])}, got {value!r}")
                sets[key] = v
            elif key in int_fields:
                sets[key] = max(0, int(value))
            elif key in float_fields:
                v = float(value)
                if v < 0:
                    raise ValueError(f"{key} must be >= 0 (0 = unlimited/off)")
                sets[key] = v
            elif key in bool_fields:
                sets[key] = 1 if value else 0
            elif key == "timezone":
                tz = str(value or "").strip()
                if tz:
                    try:
                        ZoneInfo(tz)
                    except ZoneInfoNotFoundError:
                        raise CronTimezoneError(f"unknown timezone: {tz!r}") from None
                sets[key] = tz
            elif key == "depends_on":
                deps = []
                for dep in _parse_depends(value):
                    dep_row = self._find(dep)
                    if dep_row is None:
                        raise ValueError(f"depends_on: no job {dep!r}")
                    if dep_row["id"] == row["id"]:
                        raise ValueError("a job cannot depend on itself")
                    deps.append(dep_row["id"])
                sets[key] = json.dumps(deps)
            elif key == "blackout_dates":
                sets[key] = json.dumps(_parse_blackout_dates(value))
            elif key == "rrule_month_end":
                v = str(value or "").strip().lower()
                if v not in ("clamp", "skip"):
                    raise ValueError("rrule_month_end must be 'clamp' or 'skip'")
                sets[key] = v
            elif key in payload_fields:
                try:
                    payload = json.loads(row.get("payload") or "{}")
                except (ValueError, TypeError):
                    payload = {}
                if not isinstance(payload, dict):
                    payload = {}
                payload = dict(sets.get("_payload") or payload)
                if key == "routine_mode":
                    mode = str(value or "").strip().lower()
                    if mode and mode not in (
                            "scoped", "allowlist", "token", "confirm",
                            "unlimited"):
                        raise ValueError(
                            "routine_mode must be scoped|allowlist|"
                            f"token|confirm|unlimited, got {value!r}")
                    if mode:
                        payload[key] = mode
                    else:
                        payload.pop(key, None)
                elif key == "routine_path_scope":
                    if isinstance(value, str):
                        scope = [s.strip() for s in value.split(",")
                                 if s.strip()]
                    else:
                        scope = [str(s) for s in (value or [])]
                    if scope:
                        payload[key] = scope
                    else:
                        payload.pop(key, None)
                else:  # routine_ttl_s / routine_max_uses; 0 = unlimited
                    num = float(value or 0)
                    if num < 0:
                        raise ValueError(f"{key} must be >= 0 "
                                         "(0 = unlimited)")
                    if num:
                        payload[key] = (int(num)
                                        if key == "routine_max_uses"
                                        else num)
                    else:
                        payload.pop(key, None)
                sets["_payload"] = payload
            elif key == "name":
                name = str(value or "").strip()
                if not name:
                    raise ValueError("name must not be empty")
                sets[key] = name
            elif key == "spec":
                kind, detail = parse_schedule_spec(
                    str(value), min_interval_s=getattr(self, "min_interval_s", None))
                tz = sets.get("timezone", str(row.get("timezone") or ""))
                now = time.time()
                if kind == "at" and float(detail) <= now:
                    raise ValueError("one-shot time is in the past")
                nxt = self._initial_next_run(kind, detail, now, tz)
                if nxt is None:
                    raise ValueError("schedule yields no future occurrences")
                if kind == "every":
                    spec_str = (f"{float(detail):.10f}".rstrip("0").rstrip(".")
                                if float(detail) % 1 else str(int(detail)))
                elif kind == "daily" and tz and " " not in str(detail):
                    spec_str = f"{detail} {tz}"
                else:
                    spec_str = str(detail)
                sets.update(kind=kind, spec=spec_str, next_run=nxt,
                            retry_count=0)
        if "_payload" in sets:
            sets["payload"] = _canonical_json(sets.pop("_payload"))
        sets["updated_at"] = time.time()
        cols = ", ".join(f"{k} = ?" for k in sets)
        with self.db.transaction():
            self.db.execute(f"UPDATE schedule_jobs SET {cols} WHERE id = ?",
                            (*sets.values(), row["id"]))
        return self._format_job(self._find(row["id"]))

    def revive(self, ref: str, *, when: str = "recompute") -> dict[str, Any]:
        """Revive a dead/stuck job: clear firing claim + retry count,
        re-enable, and land next_run per ``when`` (recompute = next
        grid slot, now = due immediately; a past one-shot revives to
        now under both — it has no future grid)."""
        when = (when or "recompute").strip().lower()
        if when not in {"recompute", "now"}:
            raise ValueError("when must be 'recompute' or 'now'")
        row = self._find(ref)
        if not row:
            raise LookupError(f"no job {ref!r}")
        now = time.time()
        if when == "now" or row.get("kind") == "at":
            next_run: float | None = now
        else:
            next_run, still = self._next_after_run(row, now)
            if not still or next_run is None:
                next_run = now
            next_run = self._next_non_blackout(row, next_run)
        with self.db.transaction():
            self.db.execute(
                "UPDATE schedule_jobs SET enabled = 1, next_run = ?, "
                "retry_count = 0, firing_claim = NULL, updated_at = ? "
                "WHERE id = ?", (next_run, now, row["id"]))
        return self._format_job(self._find(row["id"]))

    def revive_dead_letters(self, limit: int = 0) -> int:
        """Requeue dead-lettered notifications (0 = all). Delegates
        to the notifier — the delivery queue's owner."""
        revive = getattr(self.notifier, "revive_dead_letters", None)
        return int(revive(limit=limit)) if revive else 0

    def preview(self, ref: str, n: int = 5) -> dict[str, Any]:
        """Next ``n`` firings (no hard cap — n is the caller's ask),
        honouring blackout dates. One-shot/exhausted jobs return
        fewer, honestly."""
        if int(n) < 1:
            raise ValueError("preview n must be >= 1")
        row = self._find(ref)
        if not row:
            raise LookupError(f"no job {ref!r}")
        now = time.time()
        out: list[float] = []
        probe = dict(row)
        candidate = row.get("next_run")
        if candidate is None or float(candidate) <= now:
            if row.get("kind") == "at":
                candidate = float(candidate) if candidate else None
            else:
                candidate, still = self._next_after_run(probe, now)
                if not still:
                    candidate = None
        while candidate is not None and len(out) < int(n):
            candidate = self._next_non_blackout(probe, float(candidate))
            if candidate is None:
                break
            out.append(float(candidate))
            probe["next_run"] = float(candidate)
            nxt, still = self._next_after_run(probe, float(candidate))
            candidate = nxt if still else None
            if candidate is not None and out and candidate <= out[-1]:
                break
        return {"job": self._format_job(row), "next": out,
                "next_iso": [datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M")
                             for t in out]}

    def explain(self, ref: str) -> dict[str, Any]:
        """Why a job is / isn't firing, with copyable fix commands."""
        row = self._find(ref)
        if not row:
            raise LookupError(f"no job {ref!r}")
        job = self._format_job(row)
        now = time.time()
        reasons: list[dict[str, str]] = []
        fixes: list[str] = []
        name = job["name"]
        if not job["enabled"]:
            reasons.append({"code": "disabled",
                            "detail": "job is disabled/paused"})
            fixes.append(f"/schedule resume {name}")
        nxt = job.get("next_run")
        if job["enabled"] and not nxt:
            reasons.append({"code": "no_next_run",
                            "detail": "enabled but no next firing is stored "
                                      "(exhausted or corrupt)"})
            fixes.append(f"/schedule revive {name}")
        if nxt and float(nxt) <= now and job["enabled"]:
            overdue = int(now - float(nxt))
            grace = float(getattr(self, "missed_grace_s", MISSED_GRACE_SECONDS))
            reasons.append({"code": "overdue" if overdue > grace else "due",
                            "detail": f"due {overdue}s ago"
                                      + (" (beyond grace; missed-fire policy "
                                         f"{job['missed_fire_policy']} decides)"
                                         if overdue > grace else "")})
            fixes.append(f"/schedule run {name}")
        dep = job.get("dependency") or {}
        if dep.get("blocked"):
            reasons.append({"code": "dependency",
                            "detail": str(dep.get("detail") or "blocked")})
            for _dep_id in dep.get("missing") or []:
                fixes.append(f"/schedule update {name} depends_on=")
            fixes.append(f"/schedule explain {name}")
        if self._is_blackout_day(row, now):
            reasons.append({"code": "blackout",
                            "detail": "scheduled date is a blackout date "
                                      f"({', '.join(job['blackout_dates'])})"})
            fixes.append(f"/schedule update {name} blackout_dates=")
        claim = str(row.get("firing_claim") or "")
        if claim:
            try:
                claimed_at = float(claim.rsplit(":", 1)[1])
                age = int(now - claimed_at)
            except (ValueError, IndexError):
                age = -1
            stale = float(getattr(self, "claim_stale_after_s", 0) or 0)
            reasons.append({"code": "claim",
                            "detail": f"firing claim held ({age}s old"
                                      + (f", stale after {int(stale)}s — "
                                         "next tick can steal it)"
                                         if stale and age > stale else ")")})
            if stale and age > stale:
                fixes.append(f"/schedule revive {name}")
        if job.get("retry_count"):
            reasons.append({"code": "retrying",
                            "detail": f"retry {job['retry_count']}/"
                                      f"{job['max_retries']} pending"})
        if str(job.get("last_result") or "").startswith("job failed"):
            reasons.append({"code": "last_failed",
                            "detail": str(job["last_result"])[:200]})
            fixes.append(f"/schedule runs {name}")
        if job["id"] in getattr(self, "_active", {}):
            reasons.append({"code": "running", "detail": "a run is in flight now"})
        deferred = (getattr(self, "_deferrals", {}) or {}).get(job["id"])
        if deferred:
            reasons.append({"code": "deferred",
                            "detail": f"deferred {deferred}× under resource pressure"})
        if not getattr(self, "enabled", True):
            reasons.append({"code": "scheduler_disabled",
                            "detail": "scheduler.enabled=0 — nothing "
                                      "fires until re-enabled + restart"})
            fixes.append("/schedule health")
        elif not self.running() and not self.daemon_heartbeat()["alive"]:
            reasons.append({"code": "loop_not_running",
                            "detail": "tick loop not running here and "
                                      "no live daemon heartbeat — jobs "
                                      "fire only when the runtime is up"})
            fixes.append("/schedule health")
        if not self.running() and getattr(self, "_started_at", None):
            reasons.append({"code": "loop_stopped",
                            "detail": "tick loop died after start — restart runtime"})
            fixes.append("/schedule health")
        blocked_codes = {"disabled", "no_next_run", "dependency", "blackout",
                         "scheduler_disabled"}
        verdict = ("blocked" if any(r["code"] in blocked_codes for r in reasons)
                   else "due" if any(r["code"] in {"due", "overdue"} for r in reasons)
                   else "waiting")
        return {"job": job, "verdict": verdict, "reasons": reasons,
                "fixes": list(dict.fromkeys(fixes)),
                "preview": self.preview(ref, 3)["next_iso"]}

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
                          timezone: str = "", dst_gap: str = "skip",
                          rrule_month_end: str = "clamp",
                          ) -> float | None:
        if kind == "at":
            return float(detail)
        if kind == "every":
            return now + float(detail)
        if kind == "cron":
            return _next_cron(str(detail), datetime.fromtimestamp(now), timezone)
        if kind == "rrule":
            return _rrule_next(str(detail), now, now, timezone,
                               month_end=rrule_month_end)
        return _next_daily(str(detail), datetime.fromtimestamp(now),
                           timezone, dst_gap=dst_gap)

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
            nxt = _rrule_next(
                str(row["spec"]),
                float(row.get("created_at") or now), now, tz,
                month_end=str(row.get("rrule_month_end") or "clamp"))
            # an exhausted RRULE (COUNT/UNTIL) retires the job like a
            # one-shot — it stays in the table, disabled, for the record.
            return (nxt, True) if nxt is not None else (None, False)
        return _next_daily(str(row["spec"]), datetime.fromtimestamp(now),
                           tz, dst_gap=str(row.get("dst_gap")
                                           or "skip")), True

    #: Run statuses that count as an actual execution outcome for
    #: dependency gates.  Dispatch/skip records (detached, skipped,
    #: missed, suppressed, throttled, running) never open a gate.
    _DEPENDENCY_STATUSES = ("ran", "failed", "abandoned", "interrupted")

    def _dependency_state(self, row: dict[str, Any]) -> dict[str, Any]:
        """Dependency gate state: {ok, blocked, missing, detail}.

        Based on each dependency's latest ACTUAL run row
        (``schedule_runs``), never the ``last_result`` string prefix —
        a detached dispatch summary or a skipped firing is not a
        success.  ``depends_freshness_s`` (0 = no window, default)
        additionally requires that success to be recent.  A deleted
        dependency is a visible blocked state (``missing``), not a
        silent forever-wait.
        """
        dep_ids = _parse_depends(row.get("depends_on"))
        if not dep_ids:
            return {"ok": True, "blocked": False, "missing": [],
                    "detail": "no dependencies"}
        if self.db is None:
            return {"ok": False, "blocked": True, "missing": dep_ids,
                    "detail": "no database"}
        policy = str(row.get("depends_policy") or "all_ok").strip().lower()
        if policy not in DEPENDS_POLICIES:
            policy = "all_ok"
        freshness = float(row.get("depends_freshness_s") or 0.0)
        now = time.time()
        results: list[tuple[bool, float]] = []
        missing: list[str] = []
        for dep_id in dep_ids:
            dep = self.db.query_one(
                "SELECT id, name FROM schedule_jobs WHERE id = ?",
                (dep_id,))
            if not dep:
                missing.append(dep_id)
                results.append((False, 0.0))
                continue
            placeholders = ", ".join("?" for _ in self._DEPENDENCY_STATUSES)
            run = self.db.query_one(
                "SELECT status, ok, started_at, finished_at "
                "FROM schedule_runs WHERE job_id = ? AND status IN "
                f"({placeholders}) ORDER BY started_at DESC, rowid DESC "
                "LIMIT 1",
                (dep_id, *self._DEPENDENCY_STATUSES))
            if not run:
                # Legacy rows predate the status column: derive from
                # the ok bit, but only from an actual run row.
                run = self.db.query_one(
                    "SELECT status, ok, started_at, finished_at "
                    "FROM schedule_runs WHERE job_id = ? AND "
                    "(status IS NULL OR status = '') "
                    "ORDER BY started_at DESC, rowid DESC LIMIT 1",
                    (dep_id,))
            if not run:
                results.append((False, 0.0))
                continue
            status = self._run_status(run)
            succeeded = status == "ran" and bool(run.get("ok"))
            finished = float(run.get("finished_at")
                             or run.get("started_at") or 0.0)
            if succeeded and freshness > 0 and \
                    now - finished > freshness:
                succeeded = False
            results.append((succeeded, finished))
        if missing and policy != "any_ok":
            ok = False
        elif policy == "any_ok":
            ok = any(o for o, _ in results)
        elif policy == "latest_ok":
            latest = max(results, key=lambda r: r[1]) if results else (False, 0.0)
            ok = bool(latest[0]) and latest[1] > 0
        else:
            ok = all(o for o, _ in results)
        return {"ok": ok, "blocked": not ok, "missing": missing,
                "detail": (f"dependency deleted: {', '.join(missing)}"
                           if missing else
                           "waiting on dependency success"
                           if not ok else "dependencies ok")}

    def _dependency_ok(self, row: dict[str, Any]) -> bool:
        """True when the job's ``depends_on`` gate is open.

        See :meth:`_dependency_state`.  A deleted dependency alerts
        the owner ONCE per (job, dependency) pair instead of
        silently blocking forever.
        """
        state = self._dependency_state(row)
        if state["missing"]:
            alerted = getattr(self, "_dep_alerted", None)
            if alerted is None:
                alerted = self._dep_alerted = set()
            for dep_id in state["missing"]:
                key = (str(row.get("id") or ""), dep_id)
                if key in alerted:
                    continue
                if len(alerted) >= 4096:
                    # Alert-once memory is bounded: past the bound the
                    # set resets and a still-blocked job may re-alert
                    # once — honest repetition over unbounded growth.
                    alerted.clear()
                alerted.add(key)
                try:
                    self.notifier.publish(
                        "schedule",
                        f"⚠️ scheduled: {row.get('name')}",
                        f"job {row.get('name')!r} is blocked: its "
                        f"dependency {dep_id} was deleted, so it can "
                        "never fire. Remove the dependency or "
                        "recreate the dependency job.",
                        output_kind="scheduled",
                        alert_hints={"failed": True,
                                     "subject": str(row.get("name")),
                                     "reason": "dependency deleted"})
                except Exception:  # noqa: BLE001
                    _log.debug("dependency-deleted alert failed",
                               exc_info=True)
                self._ledger("blocked", str(row.get("id") or ""),
                             f"{row.get('name')}: dependency "
                             f"{dep_id} deleted — blocked")
        return bool(state["ok"])

    # ── missed-fire policies ───────────────────────────────────────────────

    def _missed_decision(
        self,
        row: dict[str, Any],
        now: float,
        *,
        cutoff: float | None = None,
        trigger_source: str = "tick",
    ) -> bool:
        """Decide a stale firing's fate; True = fire it (via the pool).

        Skip/blackout/ghost outcomes are recorded here; a fire
        verdict executes NOTHING — the caller dispatches through the
        same pool/gates as a normal tick firing.
        """
        job_id = row["id"]
        next_run = float(row.get("next_run") or now)
        lateness = now - next_run
        if self._is_blackout_day(row, now):
            self._skip_blackout(row, now)
            return False
        policy = str(row.get("missed_fire_policy") or "fire_now").strip().lower()
        if policy not in MISSED_FIRE_POLICIES:
            policy = "fire_now"
        too_stale = cutoff is not None and next_run < cutoff
        if policy == "fire_now" and not too_stale:
            if self.abandoned_count(job_id) > 0:
                self._defer_ghost(row, now,
                                  trigger_source=trigger_source)
                return False
            _log.info("scheduler: job %s (%s) missed its firing by %ds — "
                      "firing now (missed_fire_policy=fire_now)",
                      job_id, row.get("name"), int(lateness))
            return True
        self._advance_past_missed(row, now, policy)
        reason = (f"skipped: firing missed by {int(lateness)}s "
                  f"(missed_fire_policy={policy}"
                  f"{', too stale to fire' if too_stale else ''})")
        self._record_run(job_id, now, 0.0, False, reason, 0,
                         trigger_source, status="skipped",
                         scheduled_for=next_run)
        self._ledger("skipped", job_id,
                     f"{row.get('name')}: {reason}",
                     metadata={"policy": policy, "lateness_s": int(lateness)})
        _log.info("scheduler: job %s (%s) %s", job_id, row.get("name"), reason)
        return False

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
        (``fire_now``), else None.  ``cutoff`` (catch-up) degrades
        ``fire_now`` to ``skip`` for firings older than the bound.
        Tick/catch-up dispatch fire verdicts through the pool
        themselves; this direct form remains for single-job callers.
        """
        if self._missed_decision(row, now, cutoff=cutoff,
                                 trigger_source=trigger_source):
            return self._execute(row, trigger_source=trigger_source)
        return None

    def _dispatch_lanes(self) -> Any:
        """The shared priority-lane executor (created lazily, one per
        scheduler, ``max_concurrent`` workers named ``sched-job-*``).

        Stub schedulers (``Scheduler.__new__`` in tests) get the same
        lazy state the old semaphore path created.
        """
        if not hasattr(self, "_dispatch_executor_lock"):
            self._dispatch_executor_lock = threading.Lock()
            self._dispatch_executor = None
            self._dispatch_users = 0
            self._dispatch_local = threading.local()
            self._dispatch_submitted_peak = 0
        with self._dispatch_executor_lock:
            self._dispatch_users = getattr(
                self, "_dispatch_users", 0) + 1
            if self._dispatch_executor is None:
                from ..core.lanes import PriorityLaneExecutor
                workers = max(1, int(getattr(
                    self, "max_concurrent", 2) or 2))
                reserve = 1 if workers >= 4 else 0
                extras = getattr(getattr(self, "context", None),
                                 "extras", None)
                tune = extras.get("tune") \
                    if isinstance(extras, dict) else None
                sizing = getattr(tune, "sizing", None)
                env_reserve = getattr(
                    sizing, "lane_interactive_reserve", None)
                if isinstance(env_reserve, (int, float)) \
                        and workers >= 4:
                    reserve = max(0, min(int(env_reserve),
                                         workers - 1))
                self._dispatch_executor = PriorityLaneExecutor(
                    workers=workers,
                    # Catch-up (BACKGROUND) never takes the reserved
                    # workers on a real machine; on a narrow explicit
                    # bound every worker serves every lane and
                    # priority+aging alone order the queue.
                    interactive_reserve=reserve,
                    thread_name_prefix="sched-job",
                    # Scheduled actions are arbitrary (io/cpu/native
                    # detached): honest unknown, observed per job.
                    work_kind="unknown")
            return self._dispatch_executor

    def _release_dispatch_lanes(self) -> None:
        """Drop one dispatch user; retire idle lanes.

        The lanes exist to share one queue across concurrent
        dispatchers, not to hold threads forever: when the last
        dispatcher finishes and nothing is queued/running, the
        workers exit (thread bounds stay honest for CLI/test
        schedulers); the next dispatch recreates them.  A manual
        firing arriving while a tick batch runs still finds the
        same lanes — users only reaches zero when every batch has
        settled.
        """
        executor = None
        with self._dispatch_executor_lock:
            self._dispatch_users = max(
                0, getattr(self, "_dispatch_users", 0) - 1)
            if self._dispatch_users == 0 \
                    and self._dispatch_executor is not None:
                stats = self._dispatch_executor.stats()
                if not stats["pending"] and not stats["running"]:
                    executor = self._dispatch_executor
                    self._dispatch_executor = None
        if executor is not None:
            executor.shutdown(wait=False)

    @staticmethod
    def _dispatch_priority(trigger_source: str) -> int:
        from ..core.lanes import BACKGROUND, INTERACTIVE, STANDARD
        source = str(trigger_source or "tick").strip().lower()
        if source in ("manual", "owner", "interactive"):
            return INTERACTIVE
        if source in ("catchup", "catch_up", "startup"):
            # Between STANDARD and BACKGROUND: catch-up yields to
            # tick/manual in the queue and ages, but the interactive
            # reserve never hard-blocks it from an idle worker —
            # a slow tick batch must not starve catch-up either.
            return (STANDARD + BACKGROUND) // 2
        return STANDARD

    def _dispatch_pool(self, rows: list[dict[str, Any]],
                       trigger_source: str = "tick",
                       ) -> list[dict[str, Any]]:
        """Execute rows on the shared priority lanes.

        The one dispatch path for tick, missed-fire, catch-up and
        manual executions alike.  Outcomes in dispatch order; a
        crashing job is a tick error, never a crashed dispatch.

        Wave 3: the semaphore(1) that made concurrent tick/catch-up/
        manual callers queue whole batches behind each other is
        gone.  Every caller submits into the same lanes
        (``max_concurrent`` workers total, profile-sized): due jobs
        from different callers run in parallel, manual firings jump
        queued tick/catch-up work, catch-up yields the reserved
        worker and ages so it never starves.  Same-job overlap
        policies are decided by the callers before dispatch and by
        the claim/active gates inside ``_execute`` — unchanged.

        Memory/thread bounds (load probe 2026-12-12): each caller
        submits through a window of ``2 * max_concurrent`` futures —
        the old shape queued every row as a future at once (198 of
        200 held in the pool queue).  A dispatch re-entered from a
        lane worker (a job that itself ticks) runs inline: it is
        already inside the bound, the payload gate still caps its
        payload threads, and inline can never deadlock the lanes.
        In-memory DBs dispatch in parallel too: the Database memory
        URI is shared-cache, so lane threads see one store (the old
        inline path serialised every test/dev tick for nothing).
        """
        results: list[dict[str, Any]] = []
        if not rows:
            return results
        if not hasattr(self, "_dispatch_local"):
            self._dispatch_local = threading.local()
        if getattr(self._dispatch_local, "depth", 0) > 0:
            depth = self._dispatch_local.depth
            self._dispatch_local.depth = depth + 1
            try:
                for row in rows:
                    try:
                        results.append(self._execute(
                            row, trigger_source=trigger_source))
                    except Exception:  # noqa: BLE001
                        self._tick_errors = getattr(
                            self, "_tick_errors", 0) + 1
                        _log.exception("scheduler job crashed: %s",
                                       row.get("id"))
            finally:
                self._dispatch_local.depth = depth
            return results
        try:
            lanes = self._dispatch_lanes()
        except RuntimeError as exc:
            # Thread starvation at lane creation (wave-36 queue):
            # the lanes are an optimisation, not a gate — dispatch
            # inline so each job reaches the payload start gate,
            # which defers starved jobs with backoff and records
            # the run, instead of crashing the whole catch-up.
            _log.warning(
                "scheduler: dispatch lanes cannot start (%s) — "
                "dispatching %d job(s) inline", exc, len(rows))
            with self._dispatch_executor_lock:
                self._dispatch_users = max(
                    0, getattr(self, "_dispatch_users", 1) - 1)
                self._dispatch_executor = None
            self._dispatch_local.depth = (
                getattr(self._dispatch_local, "depth", 0) + 1)
            try:
                for row in rows:
                    try:
                        results.append(self._execute(
                            row, trigger_source=trigger_source))
                    except Exception:  # noqa: BLE001
                        self._tick_errors = getattr(
                            self, "_tick_errors", 0) + 1
                        _log.exception(
                            "scheduler job crashed: %s", row.get("id"))
            finally:
                self._dispatch_local.depth -= 1
            return results
        try:
            return self._dispatch_on_lanes(
                lanes, rows, trigger_source)
        finally:
            self._release_dispatch_lanes()

    def _dispatch_on_lanes(self, lanes: Any,
                           rows: list[dict[str, Any]],
                           trigger_source: str,
                           ) -> list[dict[str, Any]]:
        priority = self._dispatch_priority(trigger_source)
        with self._lock:
            self._running_jobs += len(rows)
        try:
            ordered: list[dict[str, Any] | None] = [None] * len(rows)
            window = max(1, 2 * int(self.max_concurrent))
            self._dispatch_submitted_peak = 0

            def _run(row: dict[str, Any]) -> dict[str, Any]:
                self._dispatch_local.depth = (
                    getattr(self._dispatch_local, "depth", 0) + 1)
                try:
                    return self._execute(
                        row, trigger_source=trigger_source)
                finally:
                    self._dispatch_local.depth -= 1

            pending: dict[Any, int] = {}
            next_idx = 0
            while next_idx < len(rows) or pending:
                while next_idx < len(rows) and len(pending) < window:
                    # A job row may declare work_kind; io/unknown
                    # label the lane job.  cpu/blocking cannot route
                    # the _run closure (unpicklable) — those jobs use
                    # the detached/native paths, never a fake label.
                    _wk = str(rows[next_idx].get("work_kind")
                              or "").strip().lower()
                    fut = lanes.submit(
                        _run, rows[next_idx], priority=priority,
                        key=None,
                        work_kind=_wk if _wk in ("io", "unknown")
                        else "")
                    pending[fut] = next_idx
                    next_idx += 1
                    self._dispatch_submitted_peak = max(
                        self._dispatch_submitted_peak, len(pending))
                done, _ = wait(pending, return_when=FIRST_COMPLETED)
                for fut in done:
                    idx = pending.pop(fut)
                    try:
                        ordered[idx] = fut.result()
                    except Exception:  # noqa: BLE001
                        self._tick_errors = getattr(
                            self, "_tick_errors", 0) + 1
                        _log.exception(
                            "scheduler job crashed: %s",
                            rows[idx].get("id"))
            results = [r for r in ordered if r is not None]
        finally:
            with self._lock:
                self._running_jobs -= len(rows)
        return results

    def _due_batches(self, now: float, *,
                     failure_label: str = "scheduler.due_query",
                     note_tick_failure: bool = True):
        """Yield due-job rows in bounded keyset batches.

        ``ORDER BY next_run, id`` with a ``(next_run, id)`` cursor:
        rows a batch reschedules into the future, defers in place
        (dependency/heavy/queue), or advances past ``now`` are never
        revisited, and every row due at ``now`` is yielded exactly
        once — pagination bounds memory, never work.  A query
        failure mid-pagination stops the sweep (recorded); the
        unvisited rows stay due for the next tick.
        ``due_batch_size=0`` is the explicit one-query opt-out.
        """
        self._due_query_failed = False
        batch = int(getattr(self, "due_batch_size", 128) or 0)
        if batch <= 0:
            try:
                yield self.db.query(
                    "SELECT * FROM schedule_jobs WHERE enabled = 1 "
                    "AND next_run IS NOT NULL AND next_run <= ? "
                    "ORDER BY next_run ASC, id ASC", (now,))
            except Exception as exc:  # noqa: BLE001
                self._due_query_failed = True
                if note_tick_failure:
                    # _note_tick_query_failure records the site;
                    # recording failure_label too would double-count
                    # one failure in the ledger.
                    self._note_tick_query_failure(exc)
                else:
                    record_failure(failure_label, exc)
            return
        cursor_run: float | None = None
        cursor_id = ""
        while True:
            try:
                if cursor_run is None:
                    rows = self.db.query(
                        "SELECT * FROM schedule_jobs WHERE enabled = 1 "
                        "AND next_run IS NOT NULL AND next_run <= ? "
                        "ORDER BY next_run ASC, id ASC LIMIT ?",
                        (now, batch))
                else:
                    rows = self.db.query(
                        "SELECT * FROM schedule_jobs WHERE enabled = 1 "
                        "AND next_run IS NOT NULL AND next_run <= ? "
                        "AND (next_run > ? OR (next_run = ? AND id > ?)) "
                        "ORDER BY next_run ASC, id ASC LIMIT ?",
                        (now, cursor_run, cursor_run, cursor_id, batch))
            except Exception as exc:  # noqa: BLE001
                self._due_query_failed = True
                if note_tick_failure:
                    # _note_tick_query_failure records the site;
                    # recording failure_label too would double-count
                    # one failure in the ledger.
                    self._note_tick_query_failure(exc)
                else:
                    record_failure(failure_label, exc)
                return
            if not rows:
                return
            yield rows
            last = rows[-1]
            cursor_run = float(last["next_run"])
            cursor_id = str(last["id"])
            if len(rows) < batch:
                return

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
            interval = max(0.001, float(row["spec"] or 10.0))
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
            nxt = _rrule_next(
                str(row["spec"]),
                float(row.get("created_at") or now), now, tz,
                month_end=str(row.get("rrule_month_end") or "clamp"))
            next_run, still_enabled = ((nxt, True) if nxt is not None
                                       else (None, False))
        else:  # daily
            tz = str(row.get("timezone") or "")
            next_run = _next_daily(
                str(row["spec"]), datetime.fromtimestamp(now), tz,
                dst_gap=str(row.get("dst_gap") or "skip"))
            still_enabled = True
        if still_enabled and next_run is not None:
            next_run = self._next_non_blackout(row, next_run)
        with self.db.transaction():
            self.db.execute(
                "UPDATE schedule_jobs SET next_run = ?, enabled = ?, "
                "retry_count = 0, updated_at = ? WHERE id = ?",
                (next_run, 1 if still_enabled else 0, time.time(), row["id"]),
            )

    def _blackout_dates(self, row: dict[str, Any]) -> set[str]:
        try:
            dates = json.loads(row.get("blackout_dates") or "[]")
        except (ValueError, TypeError):
            return set()
        return {str(d) for d in dates} if isinstance(dates, list) else set()

    def _date_in_job_tz(self, row: dict[str, Any], ts: float) -> str:
        tz_name = str(row.get("timezone") or "").strip()
        tz = None
        if tz_name:
            try:
                tz = ZoneInfo(tz_name)
            except ZoneInfoNotFoundError:
                tz = None
        return datetime.fromtimestamp(ts, tz=tz).strftime("%Y-%m-%d")

    def _is_blackout_day(self, row: dict[str, Any], now: float,
                         scheduled_for: float | None = None) -> bool:
        """True when the firing's SCHEDULED date is a blackout date.

        Evaluated against ``scheduled_for`` (default: the row's
        ``next_run``, else ``now``) in the job's timezone — a firing
        scheduled for a blackout day but ticked after midnight is
        still a blackout firing, and one scheduled before a blackout
        day but ticked late is not.
        """
        dates = self._blackout_dates(row)
        if not dates:
            return False
        when = scheduled_for
        if when is None:
            when = row.get("next_run") or now
        return self._date_in_job_tz(row, float(when)) in dates

    def _next_non_blackout(self, row: dict[str, Any],
                           candidate: float | None) -> float | None:
        """Advance ``candidate`` until it lands off every blackout day."""
        dates = self._blackout_dates(row)
        if candidate is None or not dates:
            return candidate
        probe = dict(row)
        guard = 0
        while candidate is not None and \
                self._date_in_job_tz(row, candidate) in dates and \
                guard < 3660:
            probe["next_run"] = candidate
            nxt, still = self._next_after_run(probe, candidate)
            if nxt is None or nxt <= candidate:
                # One-shot / exhausted: defer a day at a time.
                nxt = candidate + 86400.0
            candidate = nxt
            guard += 1
        return candidate

    def _skip_blackout(self, row: dict[str, Any], now: float) -> None:
        """Advance past a blackout-day firing without executing.

        The next firing never lands on the same (or another)
        blackout day.  A one-shot defers to the next non-blackout
        day (``blackout_oneshot="defer"``, default) instead of being
        silently disabled; ``"disable"`` keeps the old retire.
        """
        job_id = row["id"]
        if row.get("kind") == "at":
            policy = str(row.get("blackout_oneshot")
                         or "defer").strip().lower()
            if policy == "defer":
                base = float(row.get("next_run") or now)
                next_run = self._next_non_blackout(row, base + 86400.0)
                still_enabled = True
            else:
                next_run, still_enabled = None, False
        else:
            next_run, still_enabled = self._next_after_run(row, now)
            if still_enabled:
                next_run = self._next_non_blackout(row, next_run)
        with self.db.transaction():
            self.db.execute(
                "UPDATE schedule_jobs SET next_run = ?, enabled = ?, "
                "retry_count = 0, updated_at = ? WHERE id = ?",
                (next_run, 1 if still_enabled else 0, time.time(), job_id),
            )
        reason = "skipped: blackout date (exclusion calendar)"
        self._record_run(job_id, now, 0.0, False, reason, 0, "tick",
                         status="skipped",
                         scheduled_for=float(row.get("next_run") or now))
        self._ledger("skipped", job_id, f"{row.get('name')}: {reason}")
        _log.info("scheduler: job %s (%s) %s", job_id, row.get("name"),
                  reason)

    def catch_up_on_startup(self, *, max_age_hours: float = 24.0) -> list[dict[str, Any]]:
        """Run jobs whose ``next_run`` passed while the bot was down.

        Each missed job's own ``missed_fire_policy`` decides what happens
        (``fire_now`` / ``skip`` / ``next_only``); ``max_age_hours`` is the
        staleness bound beyond which even ``fire_now`` degrades to
        ``skip``.  Returns the outcomes of the jobs that actually fired.
        Due rows page through in bounded batches (see
        :meth:`_due_batches`); every missed job is still decided and
        dispatched in this catch-up.
        """
        if self.db is None:
            return []
        now = time.time()
        cutoff = now - max(0.0, float(max_age_hours)) * 3600
        results: list[dict[str, Any]] = []
        for rows in self._due_batches(
                now, failure_label="scheduler.catch_up_query",
                note_tick_failure=False):
            # Decisions first (skip/blackout/ghost recorded), then
            # every fire verdict dispatches through the same bounded
            # pool and overlap gate as a tick — catch-up is not a
            # serial bypass.
            fire_rows: list[dict[str, Any]] = []
            for row in rows:
                row = dict(row)
                if not self._dependency_ok(row):
                    continue
                try:
                    if self._missed_decision(
                            row, now, cutoff=cutoff,
                            trigger_source="catchup"):
                        with self._lock:
                            overlapping = row["id"] in self._active
                        policy = str(row.get("overlap_policy")
                                     or "concurrent").strip().lower()
                        if overlapping and policy == "skip":
                            self._skip_overlap(row, now)
                            continue
                        if overlapping and policy == "queue":
                            self._queued_firings.add(row["id"])
                            continue
                        fire_rows.append(row)
                except Exception:  # noqa: BLE001
                    self._tick_errors = getattr(self, "_tick_errors", 0) + 1
                    _log.exception("scheduler catch-up crashed: %s",
                                   row.get("id"))
            results.extend(self._dispatch_pool(fire_rows, "catchup"))
            for row in fire_rows:
                self._prune_runs(row["id"])
        return results

    # ── execution ────────────────────────────────────────────────────────────
    def tick(self) -> list[dict[str, Any]]:
        """Run everything due right now (see :meth:`_tick_once`).

        Stamps the in-flight tick for the stall watchdog and clears
        it on every exit path — a tick that returns is never
        reported stalled, a tick that wedges is named with its job.
        """
        self._tick_started_at = time.time()
        self._tick_job = None
        try:
            return self._tick_once()
        finally:
            self._tick_started_at = None
            self._tick_job = None
            self._tick_stall_reported_at = None

    def _tick_once(self) -> list[dict[str, Any]]:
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
        self._persist_heartbeat(now)
        _tick_start_errors = self._tick_errors
        # H-25: a due-query failure is NOT "no jobs due" — the rows
        # were never read.  _due_batches records + (after a streak)
        # alerts; unvisited jobs stay due for the next tick.  The
        # streak resets only after a sweep with no query failure.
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
        _batches_seen = 0
        for due in self._due_batches(now):
            _batches_seen += 1
            runnable: list[dict[str, Any]] = []
            for row in due:
                row = dict(row)
                job_id = row["id"]
                self._tick_job = f"{row.get('kind') or 'job'}:" \
                    f"{row.get('name') or job_id}"
                if not self._dependency_ok(row):
                    # dependency hasn't succeeded yet — leave for a later tick
                    continue
                if self._is_blackout_day(row, now):
                    # exclusion calendar: skip without running, advance
                    self._skip_blackout(row, now)
                    continue
                # Missed firing?  The job's own policy decides — but a
                # firing queued behind an active run (overlap=queue)
                # never decays into a missed firing while it waits, and
                # a fire verdict falls through to the SAME overlap /
                # pressure gates and pool as an on-time firing.
                lateness = now - float(row.get("next_run") or now)
                if lateness > self.missed_grace_s and \
                        job_id not in getattr(self, "_queued_firings", set()):
                    try:
                        if not self._missed_decision(row, now):
                            continue
                    except Exception:  # noqa: BLE001
                        self._tick_errors = getattr(self, "_tick_errors", 0) + 1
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
                        # Leave it for the next tick rather than dropping
                        # it — and mark it queued so the wait cannot
                        # decay it into a missed firing.
                        if not hasattr(self, "_queued_firings"):
                            self._queued_firings = set()
                        self._queued_firings.add(job_id)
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
                if hasattr(self, "_queued_firings"):
                    self._queued_firings.discard(job_id)
                runnable.append(row)
            if runnable:
                outcomes = self._dispatch_pool(runnable, "tick")
                results.extend(outcomes)
                for row in runnable:
                    self._prune_runs(row["id"])
        if getattr(self, "_due_query_failed", False) \
                and _batches_seen == 0:
            return []
        if not getattr(self, "_due_query_failed", False):
            self._tick_query_failures = 0
            self._tick_query_alerted = False
        self._maybe_redeliver()
        # H-25: the tick also drives the mission watchdog.
        self._tick_mission_watchdog()
        # Error-budget heartbeat: a clean tick is success; any job crash
        # or tick-level error is failure. Feeds real scheduler ratios.
        if self._tick_errors != _tick_start_errors:
            self._last_tick_error_at = time.time()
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
                    trigger_source: str, status: str = "",
                    scheduled_for: float | None = None,
                    idempotency_key: str = "") -> str | None:
        """Land one row in ``schedule_runs`` — the durable per-execution
        history.  Best-effort: a broken history table must never break a
        job's bookkeeping.  Returns the run row id (or None).

        ``status`` is the firing's true state (AA-67): derived as
        ran/failed from ``ok`` for real executions; non-executions
        pass skipped/missed explicitly, and a non-run status can
        never be journaled as ok — the guard forces ok off, so the
        success bit only ever describes a run that happened.
        """
        status = (status or "").strip().lower()
        if status in self._NON_RUN_STATUSES:
            ok = False
        elif not status:
            status = "ran" if ok else "failed"
        run_id = new_id("run")
        try:
            with self.db.transaction():
                self.db.execute(
                    """INSERT INTO schedule_runs
                       (id, job_id, started_at, finished_at, seconds, ok,
                        status, result, retry_attempt, trigger_source,
                        scheduled_for, idempotency_key)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (run_id, job_id, started, started + seconds,
                     seconds, 1 if ok else 0, status,
                     self._truncate_result(result),
                     int(retry_attempt or 0), trigger_source,
                     float(scheduled_for or 0.0), idempotency_key or ""),
                )
            return run_id
        except Exception:  # noqa: BLE001
            # Older DB without the new columns: fall back to the
            # original column set rather than losing the record.
            try:
                with self.db.transaction():
                    self.db.execute(
                        """INSERT INTO schedule_runs
                           (id, job_id, started_at, finished_at, seconds,
                            ok, status, result, retry_attempt,
                            trigger_source)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (run_id, job_id, started, started + seconds,
                         seconds, 1 if ok else 0, status,
                         self._truncate_result(result),
                         int(retry_attempt or 0), trigger_source),
                    )
                return run_id
            except Exception:  # noqa: BLE001
                _log.debug("schedule_runs record failed for %s", job_id,
                           exc_info=True)
                return None

    def _begin_attempt(self, job_id: str, started: float,
                       scheduled_for: float | None,
                       retry_attempt: int, trigger_source: str,
                       ) -> tuple[str | None, str]:
        """Persist the attempt BEFORE execution (status=running).

        A crash mid-run leaves this row as evidence; startup
        recovery marks it ``interrupted``.  Returns
        ``(run_id, idempotency_key)`` — the key is stable for this
        firing+attempt and is handed to payloads that declare they
        accept it (tool args ``_idempotency_key``, command env
        ``NM_IDEMPOTENCY_KEY``) and stored on the row / job info.
        """
        key = f"{job_id}:{float(scheduled_for or started):.3f}:" \
              f"{int(retry_attempt or 0)}"
        run_id = self._record_run(
            job_id, started, 0.0, False, "", retry_attempt,
            trigger_source, status="running",
            scheduled_for=scheduled_for, idempotency_key=key)
        return run_id, key

    def _finish_attempt(self, run_id: str | None, job_id: str,
                        started: float, seconds: float, ok: bool,
                        result: str, retry_attempt: int,
                        trigger_source: str, status: str = "",
                        scheduled_for: float | None = None,
                        idempotency_key: str = "") -> None:
        """Complete the attempt row written by :meth:`_begin_attempt`.

        Falls back to inserting a fresh row when the attempt row
        could not be written at start (broken history table then,
        healed now) — one execution, one row, either way.
        """
        status = (status or "").strip().lower()
        if status in self._NON_RUN_STATUSES:
            ok = False
        elif not status:
            status = "ran" if ok else "failed"
        if run_id:
            try:
                with self.db.transaction():
                    cur = self.db.execute(
                        "UPDATE schedule_runs SET finished_at = ?, "
                        "seconds = ?, ok = ?, status = ?, result = ?, "
                        "retry_attempt = ? WHERE id = ?",
                        (started + seconds, seconds, 1 if ok else 0,
                         status, self._truncate_result(result),
                         int(retry_attempt or 0), run_id))
                if int(getattr(cur, "rowcount", 1) or 0) == 1:
                    return
            except Exception:  # noqa: BLE001
                _log.debug("schedule_runs attempt finish failed for "
                           "%s", job_id, exc_info=True)
        self._record_run(job_id, started, seconds, ok, result,
                         retry_attempt, trigger_source, status=status,
                         scheduled_for=scheduled_for,
                         idempotency_key=idempotency_key)

    def _prune_runs(self, job_id: str) -> None:
        """Trim ``schedule_runs`` to the newest ``run_history_limit`` rows.

        K8s ``successfulJobsHistoryLimit`` as per-job data: years of
        uptime must not grow the history table forever.  Best-effort —
        pruning must never break a job's bookkeeping.
        """
        if self.db is None or not getattr(self, "run_history_limit", 200):
            return  # 0 = unlimited history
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
        if self.db is None or not getattr(self, "run_history_limit", 200):
            return 0  # 0 = unlimited history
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
            if limit and int(limit) > 0:
                rows = self.db.query(
                    "SELECT * FROM schedule_runs WHERE job_id = ? "
                    "ORDER BY started_at DESC, rowid DESC LIMIT ?",
                    (row["id"], int(limit)),
                )
            else:  # limit <= 0: full history, no cap
                rows = self.db.query(
                    "SELECT * FROM schedule_runs WHERE job_id = ? "
                    "ORDER BY started_at DESC, rowid DESC",
                    (row["id"],),
                )
        except Exception as exc:  # noqa: BLE001
            record_failure("scheduler.recent_runs", exc)
            return []
        out: list[dict[str, Any]] = []
        for r in rows:
            # AA-67: ``ok`` reads True only for a run that executed
            # and succeeded; a skipped/missed firing carries its
            # true state in ``status`` (legacy rows derive it). A
            # fenced_out run DID execute — its ok bit is the loser
            # payload's true outcome, preserved beside the status
            # (the winner's outcome stands on the job row).
            status = self._run_status(r)
            out.append({
                "job_id": r["job_id"],
                "started_at": r["started_at"],
                "seconds": round(float(r.get("seconds") or 0.0), 2),
                "ok": status in ("ran", "fenced_out")
                and bool(r.get("ok")),
                "status": status,
                "result": (r.get("result") or "")[:300],
                "retry_attempt": int(r.get("retry_attempt") or 0),
                "trigger_source": r.get("trigger_source") or "",
                "scheduled_for": r.get("scheduled_for") or None,
                "idempotency_key": r.get("idempotency_key") or "",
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

    def run_now(self, ref: str, *, consume: bool = False,
                ) -> dict[str, Any]:
        """Run a job now.  By default the schedule is NOT consumed:
        a one-shot stays armed and a recurring job keeps its
        next_run (Quartz ``triggerJob`` semantics, matching the
        user engine).  ``consume=True`` preserves the old behaviour
        (advance/disable as if the firing had happened on schedule).
        A failure with retries configured schedules its retry
        either way."""
        row = self._find(ref)
        if not row:
            raise LookupError(f"no job {ref!r}")
        # Owner/manual firing rides the INTERACTIVE lane: it jumps
        # queued tick/catch-up work instead of waiting behind a whole
        # batch (or running inline where a full payload gate would
        # refuse it).  From a lane worker it runs inline — already
        # inside the bound, never a self-deadlock.
        if getattr(getattr(self, "_dispatch_local", None),
                   "depth", 0) > 0:
            return self._execute(dict(row), trigger_source="manual",
                                 consume=consume)
        from ..core.lanes import INTERACTIVE
        lanes = self._dispatch_lanes()

        def _manual() -> dict[str, Any]:
            self._dispatch_local.depth = (
                getattr(self._dispatch_local, "depth", 0) + 1)
            try:
                return self._execute(dict(row),
                                     trigger_source="manual",
                                     consume=consume)
            finally:
                self._dispatch_local.depth -= 1

        try:
            _wk = str(row.get("work_kind") or "").strip().lower()
            return lanes.submit(
                _manual, priority=INTERACTIVE,
                work_kind=_wk if _wk in ("io", "unknown")
                else "").result()
        finally:
            self._release_dispatch_lanes()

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
            # Learning loop, read side: the in-memory classifier above
            # cannot see fixes learned in production (store_path="") —
            # a fingerprint whose fix was learned once would be
            # classified as unknown forever. Consult the shared
            # persistent KB read-only: suggest_fix loads the KB file
            # once per process and never writes, so the no-disk-write
            # on the failure path still stands. A learned fix is a
            # verdict, same as a pattern match.
            learned_fix: str | None = None
            try:
                from ..core.error_intelligence import shared_intelligence

                _learned = shared_intelligence().suggest_fix(
                    analysis.fingerprint)
                learned_fix = _learned.fix if _learned is not None else None
            except Exception:  # noqa: BLE001 - KB consult never fails the run
                learned_fix = None
            if learned_fix or analysis.fix_source in ("pattern", "learned"):
                retryable: bool | None = bool(analysis.retryable)
            elif analysis.category in (
                    ErrorCategory.VALIDATION,
                    ErrorCategory.CONFIGURATION):
                retryable = False
            else:
                retryable = None
            out = {"retryable": retryable,
                   "category": analysis.category.value}
            if learned_fix:
                out["learned_fix"] = learned_fix
            return out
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
            # Job context (Track B, item 14): the origin stamped at
            # creation rides the firing, so a tool called from a job
            # can read whose chat/profile it fires for from
            # loop_ctx — groundwork for per-profile data scoping.
            job_context = {
                "job_id": str(row.get("id") or ""),
                "job_name": str(row.get("name") or ""),
                "chat_key": str(row.get("chat_key") or ""),
                "profile_id": str(row.get("profile_id") or ""),
            }
            # Idempotency key delivery, only where the payload shape
            # declares it accepts one: tool args carrying an
            # ``_idempotency_key`` placeholder (or payload
            # ``"idempotency": true``), command env
            # ``NM_IDEMPOTENCY_KEY`` / ``{idempotency_key}``
            # placeholder.  Existing payloads are never mutated
            # into a shape their handler would reject.
            idem = str(row.get("_idempotency_key") or "")
            if idem and isinstance(payload, dict):
                if row["payload_kind"] == "tool":
                    args = payload.get("args")
                    if isinstance(args, dict) and (
                            "_idempotency_key" in args
                            or payload.get("idempotency")):
                        payload = {**payload, "args": {
                            **args, "_idempotency_key": idem}}
                elif row["payload_kind"] == "command":
                    env = dict(payload.get("env") or {})
                    env.setdefault("NM_IDEMPOTENCY_KEY", idem)
                    env.setdefault("NM_JOB_ID", str(row.get("id") or ""))
                    if row.get("_scheduled_for"):
                        env.setdefault(
                            "NM_SCHEDULED_FOR",
                            f"{float(row['_scheduled_for']):.3f}")
                    payload = {**payload, "env": env}
                    if "{idempotency_key}" in str(
                            payload.get("command") or ""):
                        payload["command"] = str(
                            payload["command"]).replace(
                                "{idempotency_key}", idem)
            if row["payload_kind"] == "message":
                box["result"] = self._run_message(payload)
            elif row["payload_kind"] == "tool":
                box["result"], box["doc"], box["silent"] = \
                    self._run_tool_report(
                        payload, job_name=str(row.get("name") or ""),
                        routine=self._is_routine(row),
                        job_context=job_context)
            else:
                box["result"], box["doc"], box["silent"] = \
                    self._run_command_report(
                        payload, job_name=str(row.get("name") or ""),
                        routine=self._is_routine(row),
                        job_context=job_context)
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
                # Lease renewal: a long guarded run restamps its
                # firing claim well inside the stale window, so it
                # is never stolen mid-flight.
                _claim_token = row.get("_claim_token")
                _stale = float(getattr(self, "claim_stale_after_s",
                                       FIRING_CLAIM_STALE_AFTER_S) or 0.0)
                _renew_every = (_stale / 3.0) if _stale > 0 else 0.0
                _last_renew = time.monotonic()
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
                    # Slice bounded by the claim-renewal cadence too:
                    # a 5s slice with a sub-second stale horizon would
                    # let the claim go stale before its first renewal.
                    _slice = self._WATCHDOG_SLICE_S
                    if _renew_every:
                        _slice = min(_slice, _renew_every)
                    worker.join(min(_slice, remaining))
                    if not worker.is_alive():
                        break
                    if _renew_every and _claim_token and \
                            time.monotonic() - _last_renew >= _renew_every:
                        _last_renew = time.monotonic()
                        if not self._renew_claim(
                                str(row.get("id") or ""), _claim_token):
                            # Renewal fenced out: either a DB error
                            # (claim still ours — keep renewing) or
                            # the claim was stolen after the stale
                            # window (winner owns the job row now).
                            # Distinguish, log provenance once at
                            # info, and stop renewing against the
                            # winner. The payload thread cannot be
                            # safely aborted; completion fencing
                            # keeps the job-row outcome exactly-once
                            # and the loser outcome is recorded
                            # honestly (status=fenced_out).
                            _cur = self._find(str(row.get("id") or "")) \
                                or {}
                            _holder = str(
                                _cur.get("firing_claim") or "")
                            if _holder and not _holder.startswith(
                                    f"{_claim_token}:"):
                                row["_claim_stolen_by"] = _holder
                                _log.info(
                                    "scheduler: job %s (%s) claim %s "
                                    "superseded by %s mid-run; winner "
                                    "owns the job row, this run's "
                                    "outcome will be recorded as "
                                    "fenced_out",
                                    row.get("id"), row.get("name"),
                                    _claim_token, _holder)
                                _renew_every = 0.0
                    # Liveness decision (core.progress, wave 62):
                    # observed position moved = progressing (slow
                    # is never wedged); unchanged past the silence
                    # window = wedged and the deadline stands.
                    decision = _liveness_for(
                        worker.ident or 0,
                        silence_window_s=float(timeout_s),
                        last_seen_units=last_seen_units)
                    if decision.progressing and \
                            decision.units != last_seen_units:
                        last_seen_units = dict(decision.units)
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
                        "job_id": job_id, "job_name": job_name,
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
            else:
                # Same read-only shared-KB consult as
                # _classify_run_failure: the in-memory intel above never
                # sees production-learned fixes.
                try:
                    from ..core.error_intelligence import shared_intelligence

                    _lf = shared_intelligence().suggest_fix(
                        analysis.fingerprint)
                    if _lf is not None and _lf.fix:
                        diagnosis += f" — learned fix: {_lf.fix}"
                except Exception:  # noqa: BLE001 - KB consult never breaks the run
                    pass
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
        """Live abandoned workers outstanding for this job (pruned).

        Dead entries AND their registry key are removed — the old
        shape kept an empty list per job that ever timed out, so
        the registry grew for the life of the process.
        """
        self._ensure_payload_gate()
        with self._lock:
            entries = [e for e in self._abandoned.get(str(job_id), [])
                       if e.get("thread") is not None
                       and e["thread"].is_alive()]
            if entries:
                self._abandoned[str(job_id)] = entries
            else:
                self._abandoned.pop(str(job_id), None)
            return len(entries)

    def total_abandoned_count(self) -> int:
        self._ensure_payload_gate()
        """Live abandoned workers outstanding across ALL jobs (pruned).

        The per-job ghost gate cannot see the pile-up: ten jobs timing
        out once each is ten live threads.  This is the number the
        start gate budgets against.
        """
        total = 0
        for job_id in list(self._abandoned.keys()):
            total += self.abandoned_count(job_id)
        return total

    def _ensure_payload_gate(self) -> None:
        # Stub schedulers (Scheduler.__new__ in tests) may lack these.
        if not hasattr(self, "_payload_start_lock"):
            self._payload_start_lock = threading.Lock()
        if not hasattr(self, "_payload_in_flight"):
            self._payload_in_flight = 0
        if not hasattr(self, "_max_total_abandoned"):
            self._max_total_abandoned = max(
                0, int(_env_float(
                    "NM_SCHEDULER_MAX_ABANDONED_WORKERS", 0)))
        if not hasattr(self, "_abandoned"):
            self._abandoned = {}
        if not hasattr(self, "_lock"):
            self._lock = threading.Lock()
        if not hasattr(self, "max_concurrent"):
            self.max_concurrent = 2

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
        self._ensure_payload_gate()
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
            # A cap of 0 is unlimited: the gate never refuses on
            # abandoned count (2026-12-13: the old default latched
            # the scheduler after two abandonments).
            abandoned = self.total_abandoned_count()
            if self._max_total_abandoned > 0 \
                    and abandoned >= self._max_total_abandoned:
                return ("abandoned worker cap reached "
                        f"({abandoned} live abandoned "
                        f"workers, cap {self._max_total_abandoned} — "
                        "the box is out of threads)")
            self._payload_in_flight += 1
            return None

    def _release_payload_slot(self) -> None:
        """Release a payload-thread slot reserved by the start gate."""
        self._ensure_payload_gate()
        with self._payload_start_lock:
            self._payload_in_flight = max(0, self._payload_in_flight - 1)

    def abandoned_workers(self, job_id: str) -> list[dict[str, Any]]:
        """Live abandoned-worker records for this job (pruned)."""
        with self._lock:
            entries = [e for e in self._abandoned.get(str(job_id), [])
                       if e.get("thread") is not None
                       and e["thread"].is_alive()]
            if entries:
                self._abandoned[str(job_id)] = entries
            else:
                self._abandoned.pop(str(job_id), None)
            return [dict(e) for e in entries]

    def _effective_max_retries(self, row: dict[str, Any],
                               failure: dict[str, Any] | None) -> int:
        """Retries this failure earns.

        The configured ``max_retries`` is honoured exactly — in
        particular ``max_retries=0`` means no retries, even for a
        classified-transient failure (the old advisory floor of 1
        overrode the owner's configuration).  A job that wants the
        floor sets ``retry_floor`` explicitly.  A failure KNOWN to
        be non-retryable (declared/validation/configuration) earns
        none regardless.
        """
        max_retries = int(row.get("max_retries") or 0)
        retryable = (failure or {}).get("retryable")
        if retryable is False:
            return 0
        if retryable is True:
            return max(max_retries, int(row.get("retry_floor") or 0))
        return max_retries

    def _should_alert_failure(self, row: dict[str, Any], *,
                              will_retry: bool, prev_failed: bool,
                              prev_retry_pending: bool,
                              declared: bool) -> bool:
        """Failure paging per the job's ``alert_on`` policy.

        Default ``exhaustion``: a failure with a retry pending does
        not page; the failure that exhausts retries DOES — even
        though the previous (suppressed) failure makes
        ``prev_failed`` true.  That was the audit bug: first failure
        suppressed for the retry, exhausted retry suppressed as
        "still failing", owner never paged.  A job that keeps
        failing firing after firing with no retries pages once
        (transition), preserving ``max_retries=0`` behaviour.
        """
        if declared and self._is_routine(row):
            return False  # routine job's own report; see _execute_claimed
        policy = str(row.get("alert_on") or "exhaustion").strip().lower()
        if policy == "never":
            return False
        if policy == "every":
            return True
        if policy == "first":
            return not prev_failed
        # exhaustion
        if will_retry:
            return False
        return (not prev_failed) or prev_retry_pending

    def _execute_detached(self, row: dict[str, Any], started: float,
                          trigger_source: str, *,
                          attempt: tuple[str | None, str] | None = None,
                          advanced: bool = False,
                          consume: bool = True,
                          reserved: bool = False) -> dict[str, Any]:
        """Dispatch a detached job off the tick loop; return at once.

        A job that declares ``detached`` has work going through no
        instrumented organ (a raw blocking library call): it is
        silent, indistinguishable from stuck from the outside, so it
        never runs on the tick's worker and is never abandoned for
        being slow.  The tick records the dispatch (status
        ``detached`` — NOT a success, and dependency gates ignore
        it) and advances the schedule; the completion callback
        records the real outcome, applies retries/alerts, and only
        then opens dependency gates.  Detached runs are counted
        (health) and bounded only by the configurable
        ``detached_cap`` (profile-adapted default; explicit 0 =
        unlimited).  ``reserved`` means the caller already holds a
        slot from :meth:`_reserve_detached_slot`; otherwise this
        dispatch reserves one itself so no path spawns unbounded.
        """
        job_id = row["id"]
        job_name = row["name"]
        now = started
        run_id, idem_key = attempt or (None, "")
        scheduled_for = row.get("next_run")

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
            self._finish_detached(row, started, box, trigger_source,
                                  attempt=attempt, consume=consume)

        summary = ("job dispatched detached; running off the tick loop "
                   "(never abandoned for being slow)")
        self._record_run(job_id, started, 0.0, False, summary, 0,
                         trigger_source, status="detached",
                         scheduled_for=scheduled_for,
                         idempotency_key=idem_key)
        if attempt is None:
            # Attempt evidence written after the dispatch record so
            # run history reads detached -> outcome (the attempt row
            # is what completion finishes).  Still before the payload
            # runs: a crash mid-detached leaves it 'running' for
            # startup recovery to mark interrupted.
            attempt = self._begin_attempt(
                job_id, started, scheduled_for,
                int(row.get("retry_count") or 0), trigger_source)
            run_id, idem_key = attempt
            row["_idempotency_key"] = idem_key
            row["_scheduled_for"] = scheduled_for
        thread = threading.Thread(
            target=_detached_target, daemon=True,
            name=f"sched-detached-{str(job_name)[:24]}-"
                 f"{str(job_id)[:8]}")
        _slot_held = reserved
        if not reserved:
            # Direct dispatch (no claimed-path reservation): take the
            # slot here so the bound holds on every path.  A refused
            # slot takes the thread-starvation path below (recorded
            # attempt + retry), never an unbounded spawn.
            _slot_held, _active, _cap = self._reserve_detached_slot()
        try:
            if not _slot_held:
                raise RuntimeError(
                    f"detached cap reached ({_active}/{_cap})")
            thread.start()
        except RuntimeError as exc:
            # Thread starvation at dispatch: clean up _active and the
            # detached count (the old code leaked the job in _active
            # forever, wedging its overlap gate), record the failed
            # attempt, and schedule per retry policy.
            if _slot_held:
                self._release_detached_slot()
            self._active_dec(job_id)
            summary = (f"job failed: cannot start detached thread "
                       f"(thread starvation — {exc})")
            # Retry/advance like any failure: never leave next_run
            # in the past to hot-loop the tick.
            retry_count = int(row.get("retry_count") or 0)
            effective_max = self._effective_max_retries(
                row, {"kind": "thread_starved", "retryable": True})
            will_retry = bool(
                int(row.get("detached_retry", 1) or 0)
                and retry_count < effective_max)
            if will_retry:
                retry_count += 1
                delay = _backoff_delay(
                    str(row.get("backoff") or "exponential"),
                    max(float(getattr(self, "retry_delay_floor_s", 10.0)
                              or 0.0),
                        float(row.get("retry_delay") or 60)),
                    retry_count,
                    max_s=float(row.get("backoff_max_s") or 0.0),
                    jitter=min(0.9, max(0.0, float(
                        row.get("backoff_jitter") or 0.0))),
                    rng=self._rng, min_delay_s=0.0)
                next_run = time.time() + delay
                summary = (f"{summary} (retry {retry_count}/"
                           f"{effective_max} in {int(delay)}s)")
                with self.db.transaction():
                    self.db.execute(
                        "UPDATE schedule_jobs SET next_run = ?, "
                        "enabled = 1, retry_count = ?, last_run = ?, "
                        "last_result = ?, updated_at = ? WHERE id = ?",
                        (next_run, retry_count, now,
                         self._truncate_result(summary), time.time(),
                         job_id))
            elif advanced or not consume:
                retry_count = 0
                current = self._find(job_id) or {}
                next_run = current.get("next_run", row.get("next_run"))
            else:
                retry_count = 0
                next_run, still_enabled = self._next_after_run(row, now)
                next_run = self._next_non_blackout(row, next_run) \
                    if still_enabled else next_run
                with self.db.transaction():
                    self.db.execute(
                        "UPDATE schedule_jobs SET next_run = ?, "
                        "enabled = ?, retry_count = 0, last_run = ?, "
                        "last_result = ?, updated_at = ? WHERE id = ?",
                        (next_run, 1 if still_enabled else 0, now,
                         self._truncate_result(summary), time.time(),
                         job_id))
            self._finish_attempt(
                run_id, job_id, started, 0.0, False, summary,
                retry_count, trigger_source, status="failed",
                scheduled_for=scheduled_for, idempotency_key=idem_key)
            _log.warning("scheduler: detached dispatch failed for %s: %s",
                         job_id, exc)
            return {
                "id": job_id, "name": job_name, "ok": False,
                "result": self._truncate_result(summary), "seconds": 0.0,
                "next_run": next_run, "will_retry": will_retry,
                "retry_count": retry_count,
                "timed_out": False, "silent": False,
                "trigger_source": trigger_source, "detached": True,
                "idempotency_key": idem_key,
            }
        if advanced or not consume:
            current = self._find(job_id) or {}
            next_run = current.get("next_run", row.get("next_run"))
            still_enabled = bool(current.get("enabled", True))
        else:
            next_run, still_enabled = self._next_after_run(row, now)
            next_run = self._next_non_blackout(row, next_run) \
                if still_enabled else next_run
        # Dispatch is not an outcome: last_result is NOT overwritten
        # with the dispatch summary (dependency gates and health
        # must not read it as success).  last_run stamps the
        # dispatch so completion can fence its last_result update.
        with self.db.transaction():
            if advanced or not consume:
                self.db.execute(
                    "UPDATE schedule_jobs SET last_run = ?, "
                    "updated_at = ? WHERE id = ?",
                    (now, time.time(), job_id))
            else:
                self.db.execute(
                    "UPDATE schedule_jobs SET last_run = ?, "
                    "next_run = ?, enabled = ?, updated_at = ? "
                    "WHERE id = ?",
                    (now, next_run, 1 if still_enabled else 0,
                     time.time(), job_id))
        self._ledger("run", job_id,
                     f"{job_name}: {summary[:160]}",
                     cost_seconds=0.0, ok=True,
                     learned="dispatched detached; completion recorded "
                             "on finish",
                     metadata={"kind": row.get("kind"),
                               "payload_kind": row.get("payload_kind"),
                               "trigger_source": trigger_source,
                               "detached": True})
        self._emit_bus("scheduler.job.dispatched", {
            "job_id": job_id, "name": job_name, "kind": row.get("kind"),
            "trigger_source": trigger_source, "detached": True,
        })
        return {
            "id": job_id, "name": job_name, "ok": True,
            "result": self._truncate_result(summary), "seconds": 0.0,
            "next_run": next_run, "will_retry": False,
            "retry_count": int(row.get("retry_count") or 0),
            "timed_out": False,
            "silent": False,
            "trigger_source": trigger_source,
            "detached": True,
            "idempotency_key": idem_key,
        }

    def _finish_detached(self, row: dict[str, Any], started: float,
                         box: dict[str, Any],
                         trigger_source: str, *,
                         attempt: tuple[str | None, str] | None = None,
                         consume: bool = True) -> None:
        """Record a detached job's real outcome when it finishes.

        Runs on the detached thread.  Retries apply exactly as for
        guarded runs (``detached_retry`` can opt out); alerting
        follows ``alert_on``.  ``last_result`` is updated only when
        no newer dispatch has happened since this one.  Never
        raises: a broken completion record must not kill the thread.
        """
        run_id, idem_key = attempt or (None, "")
        try:
            job_id = row["id"]
            job_name = row["name"]
            completed_at = time.time()
            seconds = round(completed_at - started, 2)
            declared = False
            if "error" in box:
                ok = False
                summary = f"job failed: {box['error']}"
                status = "failed"
                declared = isinstance(box["error"], _DeclaredFailure)
                failure = self._classify_run_failure(box["error"])
            else:
                ok = True
                summary = str(box.get("result") or "")
                status = "ran"
                failure = {}
            current = self._find(job_id)
            prev_result = str((current or {}).get("last_result") or "")
            prev_failed = prev_result.startswith("job failed") \
                or prev_result.startswith("job abandoned")
            prev_retry_pending = "(retry " in prev_result
            retry_count = int((current or row).get("retry_count") or 0)
            effective_max = self._effective_max_retries(row, failure)
            detached_retry = bool(int(row.get("detached_retry", 1) or 0)) \
                if row.get("detached_retry") is not None else True
            will_retry = bool(not ok and detached_retry
                              and retry_count < effective_max)
            # Fencing (wave-14G): a newer dispatch since this one
            # (last_run moved past our stamp) owns the job row. The
            # success branch below already fences on that stamp;
            # the retry branch did not — a stale detached failure
            # could clobber the newer dispatch's next_run/last_result
            # (lost work). Now both branches fence: a superseded
            # detached outcome records status=fenced_out, schedules
            # no retry, and does not page.
            _is_current = current is not None and \
                float(current.get("last_run") or 0.0) == started
            fenced_out = not _is_current
            if fenced_out:
                if will_retry:
                    summary = (f"{summary} [fenced out: retry NOT "
                               "scheduled by this run; newer "
                               "dispatch stands]")
                    will_retry = False
                else:
                    summary = (f"{summary} [fenced out: newer "
                               "dispatch stands]")
                status = "fenced_out"
                _log.info(
                    "scheduler: detached job %s (%s) completion "
                    "fenced out — dispatch stamp %r superseded by "
                    "last_run %r; newer outcome stands "
                    "(last_result=%r); loser outcome recorded in "
                    "run history (ok=%s, result=%r)",
                    job_id, job_name, started,
                    (current or {}).get("last_run"),
                    str((current or {}).get("last_result") or "")[:160],
                    ok, summary[:160])
            if will_retry:
                retry_count += 1
                delay = _backoff_delay(
                    str(row.get("backoff") or "exponential"),
                    max(float(getattr(self, "retry_delay_floor_s", 10.0)
                              or 0.0),
                        float(row.get("retry_delay") or 60)),
                    retry_count,
                    max_s=float(row.get("backoff_max_s") or 0.0),
                    jitter=min(0.9, max(0.0, float(
                        row.get("backoff_jitter") or 0.0))),
                    rng=self._rng, min_delay_s=0.0)
                summary = (f"{summary} (retry {retry_count}/"
                           f"{effective_max} in {int(delay)}s)")
                with self.db.transaction():
                    self.db.execute(
                        "UPDATE schedule_jobs SET next_run = ?, "
                        "enabled = 1, retry_count = ?, last_result = ?, "
                        "updated_at = ? WHERE id = ? "
                        "AND last_run IS ?",
                        (completed_at + delay, retry_count,
                         self._truncate_result(summary), time.time(),
                         job_id, started))
            elif not fenced_out:
                if ok or not will_retry:
                    retry_count = 0  # success / exhaustion resets
                if current is not None and \
                        float(current.get("last_run") or 0.0) == started:
                    with self.db.transaction():
                        self.db.execute(
                            "UPDATE schedule_jobs SET last_result = ?, "
                            "retry_count = ? WHERE id = ?",
                            (self._truncate_result(summary), retry_count,
                             job_id))
            self._finish_attempt(
                run_id, job_id, started, seconds, ok, summary,
                retry_count if will_retry else 0, trigger_source,
                status=status, scheduled_for=row.get("next_run"),
                idempotency_key=idem_key)
            self._ledger("run", job_id,
                         f"{job_name}: {summary[:160]}",
                         cost_seconds=seconds, ok=ok,
                         learned=("detached job fenced out; newer "
                                  "dispatch stands" if fenced_out
                                  else "detached job finished"),
                         metadata={"kind": row.get("kind"),
                                   "payload_kind": row.get("payload_kind"),
                                   "trigger_source": trigger_source,
                                   "detached": True,
                                   "fenced_out": fenced_out,
                                   "will_retry": will_retry})
            self._emit_bus("scheduler.job.finished", {
                "job_id": job_id, "name": job_name, "kind": row.get("kind"),
                "ok": ok, "seconds": seconds, "will_retry": will_retry,
                "retry_count": retry_count, "timed_out": False,
                "trigger_source": trigger_source,
                "detached": True,
                "fenced_out": fenced_out,
            })
            alert = False
            if fenced_out:
                alert = False  # the newer dispatch owns the report
            elif not ok:
                alert = self._should_alert_failure(
                    row, will_retry=will_retry, prev_failed=prev_failed,
                    prev_retry_pending=prev_retry_pending,
                    declared=declared)
            elif not self._is_routine(row) and \
                    row.get("payload_kind") != "message" and \
                    not box.get("silent"):
                alert = True
            if alert:
                try:
                    from .job_reports import failure_doc

                    self.notifier.publish(
                        "schedule",
                        f"{'✅' if ok else '❌'} scheduled: {job_name}",
                        "" if not ok else summary[:2000],
                        doc=failure_doc(job_name, summary) if not ok else None,
                        output_kind="scheduled",
                        output_meta={"job": job_name, "ok": ok,
                                     "attempt": f"run:{started:.6f}"},
                        alert_hints=({"failed": True, "subject": job_name,
                                      "reason": summary[:500]}
                                     if not ok else None),
                    )
                except Exception:  # noqa: BLE001 - alert never breaks completion
                    record_failure("scheduler.detached_notify",
                                   RuntimeError("detached alert failed"))
        except Exception:  # noqa: BLE001 - completion never raises
            _log.debug("detached completion failed for %s", row.get("id"),
                       exc_info=True)
        finally:
            self._release_detached_slot()
            self._active_dec(row.get("id", ""))

    def _execute(self, row: dict[str, Any], *,
                 trigger_source: str = "tick",
                 consume: bool | None = None) -> dict[str, Any]:
        started_at = time.time()
        now = started_at
        job_id = row["id"]
        job_name = row["name"]
        if consume is None:
            # Manual runs do not consume the schedule by default
            # (Quartz triggerJob semantics, matching the user
            # engine's run_now); tick/catch-up firings do.
            consume = trigger_source != "manual"
        concurrent = str(row.get("overlap_policy")
                         or "concurrent").strip().lower() == "concurrent"
        # H-25 atomic claim: a second process that already claimed
        # this firing makes this execution a no-op (not a duplicate),
        # unless the job's overlap policy is concurrent.
        _claim = self._claim_job(job_id, now=now, concurrent=concurrent)
        if _claim is None:
            _log.warning("scheduler: job %s already claimed by another "
                         "driver — skipping this firing", job_id)
            return {"id": job_id, "name": job_name, "ok": False,
                    "result": "skipped: already claimed by another driver",
                    "seconds": 0.0, "next_run": row.get("next_run"),
                    "will_retry": False, "retry_count": 0,
                    "timed_out": False, "silent": False,
                    "trigger_source": trigger_source}
        advanced_next: float | None = None
        advanced = False
        if concurrent and consume:
            # Advance the schedule AT CLAIM TIME so the next firing
            # can become due (and run concurrently) while this one
            # is still executing.  CAS on the snapshot next_run so
            # two concurrent firings cannot both advance the same
            # slot, and a reschedule in between is not clobbered.
            try:
                nxt, still = self._next_after_run(row, now)
                if still:
                    nxt = self._next_non_blackout(row, nxt)
                with self.db.transaction():
                    cur = self.db.execute(
                        "UPDATE schedule_jobs SET next_run = ?, "
                        "enabled = ?, updated_at = ? WHERE id = ? "
                        "AND next_run IS ?",
                        (nxt, 1 if still else 0, time.time(), job_id,
                         row.get("next_run")))
                if int(getattr(cur, "rowcount", 1) or 0) == 1:
                    advanced, advanced_next = True, nxt
            except Exception as exc:  # noqa: BLE001
                record_failure("scheduler.concurrent_advance", exc)
        try:
            return self._execute_claimed(
                row, trigger_source=trigger_source, _claim=_claim,
                started_at=started_at, consume=consume, advanced=advanced,
                advanced_next=advanced_next)
        finally:
            self._release_claim(job_id, _claim)

    def _execute_claimed(self, row: dict[str, Any], *,
                         trigger_source: str = "tick",
                         _claim: str | None = None,
                         started_at: float | None = None,
                         consume: bool = True,
                         advanced: bool = False,
                         advanced_next: float | None = None,
                         ) -> dict[str, Any]:
        started_at = time.time() if started_at is None else started_at
        job_id = row["id"]
        job_name = row["name"]
        scheduled_for = row.get("next_run")
        self._deferrals.pop(job_id, None)
        self._emit_bus("scheduler.job.started", {
            "job_id": job_id, "name": job_name, "kind": row.get("kind"),
            "payload_kind": row.get("payload_kind"),
            "trigger_source": trigger_source,
            "chat_key": str(row.get("chat_key") or ""),
            "profile_id": str(row.get("profile_id") or ""),
        })
        exec_row = dict(row)
        exec_row["_claim_token"] = _claim
        exec_row["_scheduled_for"] = scheduled_for
        self._active_inc(job_id)
        _detached = False
        try:
            if row.get("detached"):
                _reserved, active_detached, cap = \
                    self._reserve_detached_slot()
                if not _reserved:
                    # Configured cap reached: defer, never drop.
                    delay = max(1.0, float(row.get("retry_delay") or 60))
                    summary = (f"deferred: detached cap reached "
                               f"({active_detached}/{cap}); retry in "
                               f"{int(delay)}s")
                    with self.db.transaction():
                        self.db.execute(
                            "UPDATE schedule_jobs SET next_run = ?, "
                            "enabled = 1, updated_at = ? WHERE id = ?",
                            (time.time() + delay, time.time(), job_id))
                    _run_id, _idem = self._begin_attempt(
                        job_id, started_at, scheduled_for,
                        int(row.get("retry_count") or 0), trigger_source)
                    self._finish_attempt(
                        _run_id, job_id, started_at, 0.0, False, summary, 0,
                        trigger_source, status="skipped",
                        scheduled_for=scheduled_for,
                        idempotency_key=_idem)
                    return {"id": job_id, "name": job_name, "ok": False,
                            "result": summary, "seconds": 0.0,
                            "next_run": time.time() + delay,
                            "will_retry": True,
                            "retry_count": int(row.get("retry_count") or 0),
                            "timed_out": False, "silent": False,
                            "trigger_source": trigger_source,
                            "detached": True,
                            "idempotency_key": _idem}
                _detached = True
                return self._execute_detached(
                    exec_row, started_at, trigger_source, attempt=None,
                    advanced=advanced, consume=consume, reserved=True)
            # Persisted attempt: evidence exists before the payload runs.
            attempt = self._begin_attempt(
                job_id, started_at, scheduled_for,
                int(row.get("retry_count") or 0), trigger_source)
            run_id, idem_key = attempt
            exec_row["_idempotency_key"] = idem_key
            timeout_s = float(row.get("run_timeout_s") or 0.0) \
                or self.wall_seconds
            self._last_guard_timeout = None
            ok, summary, timed_out, declared, report_doc, \
                silent_reason = self._run_payload_guarded(exec_row,
                                                         timeout_s)
        finally:
            if not _detached:
                self._active_dec(job_id)
        completed_at = time.time()
        seconds = round(completed_at - started_at, 2)
        # -- retry policy -------------------------------------------------
        # Configured max_retries is honoured exactly (0 = none);
        # retry_floor is the explicit opt-in floor for classified-
        # transient failures; known-non-retryable earns none.
        max_retries = int(row.get("max_retries") or 0)
        retry_delay = max(
            float(getattr(self, "retry_delay_floor_s", 10.0) or 0.0),
            float(row.get("retry_delay") or 60))
        backoff = str(row.get("backoff") or "exponential")
        backoff_max_s = float(row.get("backoff_max_s") or 0.0)
        backoff_jitter = min(0.9, max(0.0, float(row.get("backoff_jitter") or 0.0)))
        retry_count = int(row.get("retry_count") or 0)
        attempts = retry_count + (0 if ok else 1)
        failure = getattr(self, "_last_run_failure", None) or {}
        effective_max = self._effective_max_retries(row, failure)
        will_retry = False
        refire_owed = False
        if timed_out:
            # Abandoned is not failed (owner doctrine, wave 16 pin):
            # the failure streak is untouched, no retry is burned,
            # and a one-shot is owed a refire instead of being
            # consumed dead.  Recurring jobs advance on their own
            # clock; the ghost gate defers the refire while the
            # abandoned worker is still alive.
            attempts = retry_count
            if consume and row.get("kind") == "at":
                next_run = completed_at + retry_delay
                still_enabled = True
                refire_owed = True
                summary = (f"{summary} (refire owed in "
                           f"{int(retry_delay)}s)")
            elif advanced:
                next_run = advanced_next
                still_enabled = next_run is not None
            elif not consume:
                current = self._find(job_id) or {}
                next_run = current.get("next_run", row.get("next_run"))
                still_enabled = bool(current.get("enabled", True))
            else:
                next_run, still_enabled = self._next_after_run(
                    row, completed_at)
                if still_enabled:
                    next_run = self._next_non_blackout(row, next_run)
        elif not ok and retry_count < effective_max:
            will_retry = True
            retry_count += 1
            delay = _backoff_delay(backoff, retry_delay, retry_count,
                                  max_s=backoff_max_s, jitter=backoff_jitter,
                                  rng=self._rng, min_delay_s=0.0)
            # Retry delay is measured from COMPLETION, not start.
            next_run = completed_at + delay
            still_enabled = True
            summary = (f"{summary} (retry {retry_count}/{effective_max} "
                       f"in {int(delay)}s, {backoff} backoff)")
        elif advanced:
            # Schedule already advanced at claim time; completion
            # must not overwrite the next firing's slot.  A retry
            # (handled above) may pull it earlier, never later.
            retry_count = 0
            next_run = advanced_next
            still_enabled = next_run is not None
        elif not consume:
            # Manual run: schedule untouched (retry above is the
            # one exception — a failed manual run with retries
            # configured schedules its retry).
            retry_count = 0
            current = self._find(job_id) or {}
            next_run = current.get("next_run", row.get("next_run"))
            still_enabled = bool(current.get("enabled", True))
        else:
            retry_count = 0  # success or exhaustion resets the streak
            next_run, still_enabled = self._next_after_run(row, completed_at)
            if still_enabled:
                next_run = self._next_non_blackout(row, next_run)
        if will_retry and advanced and advanced_next is not None:
            next_run = min(next_run, advanced_next)
        prev_result = str(row.get("last_result") or "")
        prev_failed = prev_result.startswith("job failed") \
            or prev_result.startswith("job abandoned")
        prev_retry_pending = "(retry " in prev_result
        # Completion UPDATE, fenced by the firing claim: a stale
        # claimant (claim stolen after the stale window, job
        # disabled/rescheduled meanwhile) cannot overwrite the
        # winner or resurrect the job.  Concurrent firings under a
        # synthetic token update only outcome fields, CAS-guarded
        # on the advanced slot for retry pull-in.
        fenced_out = False
        try:
            with self.db.transaction():
                if _claim and not _claim.startswith("concurrent:"):
                    if advanced or not consume:
                        cur = self.db.execute(
                            "UPDATE schedule_jobs SET last_run = ?, "
                            "last_result = ?, retry_count = ?, "
                            "updated_at = ? WHERE id = ? AND "
                            "firing_claim LIKE ?",
                            (started_at, self._truncate_result(summary),
                             retry_count, time.time(), job_id,
                             f"{_claim}:%"))
                        if will_retry or refire_owed:
                            self.db.execute(
                                "UPDATE schedule_jobs SET next_run = ?, "
                                "enabled = 1 WHERE id = ? AND "
                                "firing_claim LIKE ? AND "
                                "(next_run IS NULL OR next_run > ?)",
                                (next_run, job_id, f"{_claim}:%",
                                 next_run))
                    else:
                        cur = self.db.execute(
                            "UPDATE schedule_jobs SET last_run = ?, "
                            "last_result = ?, next_run = ?, "
                            "enabled = ?, retry_count = ?, "
                            "updated_at = ? WHERE id = ? AND "
                            "firing_claim LIKE ?",
                            (started_at, self._truncate_result(summary),
                             next_run, 1 if still_enabled else 0,
                             retry_count, time.time(), job_id,
                             f"{_claim}:%"))
                    fenced_out = int(getattr(cur, "rowcount", 1) or 0) == 0
                elif _claim and _claim.startswith("concurrent:"):
                    cur = self.db.execute(
                        "UPDATE schedule_jobs SET last_run = ?, "
                        "last_result = ?, retry_count = ?, "
                        "updated_at = ? WHERE id = ? AND "
                        "last_run IS NOT ?",
                        (started_at, self._truncate_result(summary),
                         retry_count, time.time(), job_id, started_at))
                    if will_retry or refire_owed:
                        self.db.execute(
                            "UPDATE schedule_jobs SET next_run = ?, "
                            "enabled = 1 WHERE id = ? AND "
                            "(next_run IS NULL OR next_run > ?)",
                            (next_run, job_id, next_run))
                else:
                    self.db.execute(
                        "UPDATE schedule_jobs SET last_run = ?, "
                        "last_result = ?, next_run = ?, enabled = ?, "
                        "retry_count = ?, updated_at = ? WHERE id = ?",
                        (started_at, self._truncate_result(summary),
                         next_run, 1 if still_enabled else 0,
                         retry_count, time.time(), job_id))
        except Exception as exc:  # noqa: BLE001
            record_failure("scheduler.execute_completion", exc)
            _log.exception("scheduler completion update failed: %s",
                           job_id)
        winner_claim = ""
        if fenced_out:
            # Correct fencing, not lost work (wave-14G verdict): the
            # completion UPDATE is CAS-fenced on the firing claim, so
            # exactly one claimant's outcome stands on the job row.
            # This is the expected loser path when a claim is stolen
            # after the stale window — log it at INFO with full
            # provenance (winner/loser claims, both outcomes), never
            # as a WARN alarm. The loser outcome is still recorded
            # honestly below: status=fenced_out in run history, its
            # true ok/summary preserved, and no retry is claimed —
            # the fenced retry UPDATE did not land, so will_retry
            # must not say one was scheduled.
            current = self._find(job_id) or {}
            winner_claim = str(current.get("firing_claim") or "")
            next_run = current.get("next_run", next_run)
            retry_count = int(current.get("retry_count") or 0)
            if will_retry:
                summary = (f"{summary} [fenced out: retry NOT "
                           "scheduled by this run; winner stands]")
                will_retry = False
            else:
                summary = (f"{summary} [fenced out: winner's "
                           "outcome stands]")
            _log.info(
                "scheduler: job %s (%s) completion fenced out — "
                "loser claim %s superseded by winner claim %s; "
                "winner outcome stands (last_result=%r); loser "
                "outcome recorded in run history (ok=%s, "
                "result=%r, idempotency_key=%s)",
                job_id, job_name, _claim, winner_claim or "(released)",
                str(current.get("last_result") or "")[:160], ok,
                summary[:160], idem_key)
        self._finish_attempt(
            run_id, job_id, started_at, seconds, ok, summary,
            retry_count if will_retry else 0, trigger_source,
            status=("abandoned" if timed_out
                    else "fenced_out" if fenced_out else ""),
            scheduled_for=scheduled_for, idempotency_key=idem_key)
        learned = ""
        if fenced_out:
            learned = ("fenced out; winner claim stands; loser "
                       "outcome recorded honestly, no retry "
                       "scheduled by the loser")
        elif will_retry:
            learned = (f"failed; retry {retry_count}/{effective_max} scheduled "
                       f"({backoff} backoff)")
        elif not ok and max_retries:
            if failure.get("retryable") is False:
                learned = ("not retried — failure is not retryable "
                           f"({failure.get('category') or 'unknown'})")
            else:
                learned = "retries exhausted - owner alerted"
        elif timed_out:
            learned = "run timed out; worker abandoned"
        elif ok and silent_reason:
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
                               "fenced_out": fenced_out,
                               "claim": _claim or "",
                               "winner_claim": winner_claim,
                               "chat_key": str(row.get("chat_key") or ""),
                               "profile_id": str(row.get("profile_id") or ""),
                               "silent": bool(ok and silent_reason)})
        self._emit_bus("scheduler.job.finished", {
            "job_id": job_id, "name": job_name, "kind": row.get("kind"),
            "ok": ok, "seconds": seconds, "will_retry": will_retry,
            "retry_count": retry_count, "timed_out": timed_out,
            "trigger_source": trigger_source,
            "fenced_out": fenced_out,
            "claim": _claim or "",
            "winner_claim": winner_claim,
            "chat_key": str(row.get("chat_key") or ""),
            "profile_id": str(row.get("profile_id") or ""),
        })
        # Alerting: failures per alert_on (exhaustion pages — see
        # _should_alert_failure); successes except routine/message/
        # silent.  A fenced-out completion never pages (the winner
        # owns the report).
        alert = True
        if fenced_out:
            alert = False
        elif not ok:
            alert = self._should_alert_failure(
                row, will_retry=will_retry, prev_failed=prev_failed,
                prev_retry_pending=prev_retry_pending,
                declared=declared)
        if ok and self._is_routine(row):
            alert = False
        if ok and row.get("payload_kind") == "message":
            alert = False
        if ok and silent_reason:
            alert = False
        if alert:
            alert_meta = {"job": job_name, "ok": ok,
                          "attempt": f"run:{started_at:.6f}"}
            try:
                title = f"{'✅' if ok else '❌'} scheduled: {job_name}"
                if report_doc is not None:
                    self.notifier.publish(
                        "schedule", title, "", doc=report_doc,
                        output_kind="scheduled",
                        output_meta=alert_meta,
                    )
                elif not ok:
                    from .job_reports import chat_failure_line, command_failure_doc, failure_doc

                    _fail_doc = failure_doc(job_name, summary)
                    if row.get("payload_kind") == "command":
                        try:
                            _cmd = str((json.loads(
                                row.get("payload") or "{}") or {}
                            ).get("command") or "")
                        except Exception:  # noqa: BLE001
                            _cmd = ""
                        if _cmd:
                            _fail_doc = command_failure_doc(
                                job_name, _cmd, summary)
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
            "result": self._truncate_result(summary),
            "seconds": seconds,
            "next_run": next_run, "will_retry": will_retry,
            "retry_count": retry_count, "attempts": attempts,
            "timed_out": timed_out,
            "silent": bool(ok and silent_reason),
            "trigger_source": trigger_source,
            "fenced_out": fenced_out,
            "claim": _claim or "",
            "winner_claim": winner_claim,
            "idempotency_key": idem_key,
        }

    def _job_call_context(self, job_context: dict[str, Any]) -> Any | None:
        """Per-firing call context carrying the job origin.

        A shallow copy of the scheduler's AgentContext whose
        ``loop_ctx`` names the job and its stamped origin — the
        registry's per-call context (Track B, item 9) delivers it to
        tools reading ``registry.context.loop_ctx`` without mutating
        the shared context. ``None`` when the scheduler has no
        context to copy (test doubles).
        """
        base = getattr(self, "context", None)
        if base is None or not job_context:
            return None
        try:
            import copy

            call_context = copy.copy(base)
            call_context.loop_ctx = dict(job_context)
            return call_context
        except Exception:  # noqa: BLE001 - origin is groundwork, not fatal
            return None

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
                         routine: bool = False,
                         job_context: dict[str, Any] | None = None
                         ) -> tuple[str, Any, Any]:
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
        _call_kw: dict[str, Any] = {}
        _call_context = self._job_call_context(job_context or {})
        if _call_context is not None and "context" not in args \
                and "context" not in _authority:
            _call_kw["context"] = _call_context
        outcome = tools.call(
            tool, capabilities=self.grant_for_tool(tool, args),
                             **_authority, **args, **_call_kw)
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
        if declared is not None and isinstance(value, dict) \
                and value.get("skipped") is True \
                and value.get("status") in ("not_configured",
                                            "disabled"):
            # A labelled configuration skip is not a failure even
            # when the tool shapes it ok=False: the owner has not
            # configured the feature, so the run journals quietly
            # instead of raising a RuntimeError for error
            # intelligence to escalate as unknown (wave-14G sync
            # tick). The label must be explicit — a bare ok=False
            # still declares failure exactly as before.
            declared = None
            doc = None
            silent = f"skipped — {value.get('status')}"
            text = f"{tool}:\n{text}"
            if _note:
                text += f"\n\n{_note}"
            return text, doc, silent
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
                            routine: bool = False,
                            job_context: dict[str, Any] | None = None
                            ) -> tuple[str, Any, Any]:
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
        _env = payload.get("env")
        _call_kw: dict[str, Any] = {}
        if isinstance(_env, dict) and _env:
            _call_kw["env"] = {str(k): str(v) for k, v in _env.items()}
        _call_context = self._job_call_context(job_context or {})
        if _call_context is not None and "context" not in _authority:
            _call_kw["context"] = _call_context
        outcome = tools.call(
            "shell_run", command=command,
            capabilities=self.grant_for_command(),
            **_authority, **_call_kw,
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

    # ── tick-stall watchdog ──────────────────────────────────────────────
    def _start_tick_watchdog(self) -> None:
        """Start the tick-stall watchdog thread. Idempotent; a
        non-positive stall threshold disables it entirely.  A
        thread-starved start is recorded, never raised into boot —
        scheduling without the watch beats not scheduling."""
        if float(getattr(self, "_tick_stall_s", 0) or 0) <= 0:
            return
        thread = getattr(self, "_tick_watchdog_thread", None)
        if thread is not None and thread.is_alive():
            return
        self._tick_watchdog_stop.clear()
        thread = threading.Thread(
            target=self._tick_watchdog_loop, daemon=True,
            name="scheduler-watchdog")
        self._tick_watchdog_thread = thread
        try:
            thread.start()
        except RuntimeError as exc:
            self._tick_watchdog_thread = None
            record_failure("scheduler.tick_watchdog_start", exc)
            _log.error("scheduler tick watchdog failed to start "
                       "(thread starvation): %s", exc)

    def _stop_tick_watchdog(self) -> None:
        """Stop the tick-stall watchdog (bounded join)."""
        stop = getattr(self, "_tick_watchdog_stop", None)
        if stop is not None:
            stop.set()
        thread = getattr(self, "_tick_watchdog_thread", None)
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=5.0)
        if thread is not None and not thread.is_alive():
            self._tick_watchdog_thread = None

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

        Detection only — no job is killed.  The loop thread's stack
        is captured so the log says which job wedged the tick and
        where; one report per episode (re-armed when a tick
        completes, and at most one per threshold window while the
        same tick stays wedged).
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
        if reported_at is not None and \
                time.time() - float(reported_at) < stall_s:
            return
        self._tick_stall_reported_at = time.time()
        job = getattr(self, "_tick_job", None) or "?"
        stack = ""
        worker = getattr(self, "_thread", None) or \
            getattr(self, "_worker_thread", None)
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
            record_failure(
                "scheduler.tick_stall",
                RuntimeError(detail + ("\n" + stack if stack else "")))
        except Exception:  # noqa: BLE001 - journaling never breaks the watch
            pass

    def start(self, *, catch_up: bool = True,
              catch_up_max_age_hours: float = 24.0) -> bool:
        """Start the tick loop.  Catch-up runs IN the loop thread:
        boot never blocks indefinitely on missed jobs.  Each start
        bumps the loop generation; a zombie loop from a previous
        start (stop timed out while a tick was wedged) sees a stale
        generation and exits instead of double-ticking."""
        if not getattr(self, "enabled", True):
            _log.warning("scheduler start() refused: scheduler is "
                         "DISABLED (scheduler.enabled=0) — jobs will "
                         "not fire")
            return False
        if self._thread is not None and self._thread.is_alive() \
                and not getattr(self, "_stopping", False):
            return False
        self._generation = getattr(self, "_generation", 0) + 1
        generation = self._generation
        self._stopping = False
        self._stop.clear()
        self._started_at = time.time()
        self._thread = threading.Thread(
            target=self._loop, args=(generation, catch_up,
                                     catch_up_max_age_hours),
            name="scheduler", daemon=True)
        try:
            self._thread.start()
        except RuntimeError as exc:
            # Thread starvation at boot: reset to a clean not-running
            # state so health tells the truth and a later start()
            # can retry, instead of raising into boot with _thread
            # pointing at a thread that never ran.
            self._thread = None
            self._stopping = True
            self._stop.set()
            record_failure("scheduler.start_thread", exc)
            _log.error("scheduler start failed (thread starvation): %s",
                       exc)
            return False
        self._start_tick_watchdog()
        _log.info("scheduler started (tick %.0fs)", self.tick_seconds)
        return True

    def stop(self, timeout: float | None = None) -> None:
        """Stop the loop: mark stopping + bump generation first (so
        the loop exits after its current tick even if the bounded
        join times out), then wait bounded."""
        self._stopping = True
        self._generation = getattr(self, "_generation", 0) + 1
        self._stop.set()
        self._stop_tick_watchdog()
        executor = getattr(self, "_dispatch_executor", None)
        if executor is not None:
            # Retire the lanes with the loop; the next dispatch (or a
            # restart) recreates them lazily at the current width.
            # wait=False: a wedged job must not wedge stop().
            self._dispatch_executor = None
            try:
                executor.shutdown(wait=False)
            except Exception as exc:  # noqa: BLE001
                record_failure("scheduler.lanes_shutdown", exc)
        if self._thread is not None:
            self._thread.join(
                timeout=self.tick_seconds + 5 if timeout is None
                else max(0.0, float(timeout)))
            if not self._thread.is_alive():
                self._thread = None

    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive() \
            and not getattr(self, "_stopping", False)

    def _persist_heartbeat(self, now: float) -> None:
        """Persist last-tick so OTHER processes (CLI health) can tell
        a live daemon from a dead one.  Best-effort, never raises."""
        if self.db is None:
            return
        try:
            # Wave 44: DDL once per process, not every tick.
            if not getattr(self, "_heartbeat_table_ready", False):
                self.db.execute(
                    "CREATE TABLE IF NOT EXISTS scheduler_meta "
                    "(key TEXT PRIMARY KEY, "
                    "value TEXT NOT NULL DEFAULT '')")
                self._heartbeat_table_ready = True
            self.db.execute(
                "INSERT INTO scheduler_meta (key, value) VALUES "
                "('last_tick_at', ?), ('last_tick_pid', ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (repr(float(now)), str(os.getpid())))
        except Exception as exc:  # noqa: BLE001
            # Re-run the DDL next tick (table dropped / DB swapped).
            self._heartbeat_table_ready = False
            record_failure("scheduler.persist_heartbeat", exc)

    def daemon_heartbeat(self) -> dict[str, Any]:
        """Last tick persisted by any process sharing this DB."""
        out: dict[str, Any] = {"last_tick_at": None, "age_s": None,
                               "pid": None, "alive": False}
        if self.db is None:
            return out
        try:
            rows = self.db.query(
                "SELECT key, value FROM scheduler_meta WHERE key IN "
                "('last_tick_at', 'last_tick_pid')") or []
        except Exception:  # noqa: BLE001 - table may not exist yet
            return out
        vals = {r.get("key"): r.get("value") for r in rows}
        try:
            ts = float(vals.get("last_tick_at") or 0) or None
        except (TypeError, ValueError):
            ts = None
        out["last_tick_at"] = ts
        out["pid"] = vals.get("last_tick_pid")
        if ts:
            age = max(0.0, time.time() - ts)
            out["age_s"] = round(age, 1)
            out["alive"] = age <= max(3 * self.tick_seconds,
                                      self.tick_seconds + 120.0)
        return out

    def disabled_note(self) -> str:
        """Owner-visible warning when jobs cannot fire, else ''."""
        if not getattr(self, "enabled", True):
            return ("⚠️ scheduler is DISABLED (scheduler.enabled=0): "
                    "jobs register/list but nothing fires until it is "
                    "re-enabled and the runtime restarted")
        if not self.running():
            hb = self.daemon_heartbeat()
            if hb["alive"]:
                return ""
            return ("⚠️ scheduler tick loop is not running in this "
                    "process and no live daemon heartbeat was seen — "
                    "jobs will not fire until the runtime is up")
        return ""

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
            "tick_job": getattr(self, "_tick_job", None),
            "tick_age_s": (
                None if getattr(self, "_tick_started_at", None) is None
                else round(time.time()
                           - float(self._tick_started_at), 1)),
            "tick_stall_s": float(
                getattr(self, "_tick_stall_s", 0) or 0),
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
            out["max_concurrent"] = int(
                getattr(self, "max_concurrent", 0) or 0)
            _lanes = getattr(self, "_dispatch_executor", None)
            out["lanes"] = (_lanes.stats()
                            if _lanes is not None else None)
            out["enabled"] = bool(getattr(self, "enabled", True))
            out["tool_grant_mode"] = getattr(
                self, "tool_grant_mode", "minimal")
            out["daemon_heartbeat"] = self.daemon_heartbeat()
            # loop state: running | not-started (this instance never spun
            # the thread — CLI/test contexts) | stopped (start() was
            # called but the thread died — a real degradation).
            out["loop_state"] = (
                "disabled" if not out["enabled"]
                else "running" if alive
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
                "due_now": sum(
                    1 for j in enabled
                    if j.get("next_run") and 0 < float(j["next_run"]) <= now),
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
            if out["loop_state"] == "disabled":
                reasons.append(
                    "scheduler DISABLED (scheduler.enabled=0 / "
                    "NM_SCHEDULER_ENABLED=0) — jobs register and list "
                    "but nothing fires; re-enable and restart")
            if out["loop_state"] == "not-started":
                hb = out.get("daemon_heartbeat") or {}
                if hb.get("alive"):
                    out["notes"].append(
                        "tick loop not started in THIS process, but a "
                        f"daemon heartbeat {hb.get('age_s')}s ago "
                        f"(pid {hb.get('pid')}) shows the live runtime "
                        "is ticking — jobs fire there")
                elif hb.get("last_tick_at"):
                    out["notes"].append(
                        "tick loop not started in this process and the "
                        f"last daemon heartbeat is {hb.get('age_s')}s "
                        "old — no live runtime is ticking; jobs will "
                        "not fire until it starts")
                else:
                    out["notes"].append(
                        "tick loop not started in this process and no "
                        "daemon heartbeat has ever been recorded — "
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
            # Truthful verdict: tick errors, a stale tick, overdue
            # jobs, abandoned workers and stuck claims all degrade.
            try:
                if getattr(self, "_tick_query_failures", 0):
                    reasons.append(
                        f"tick query failing "
                        f"({self._tick_query_failures} consecutive)")
                last_err = getattr(self, "_last_tick_error_at", None)
                if last_err and now - last_err <= max(
                        2 * self.tick_seconds, 60.0):
                    reasons.append("recent tick error "
                                   f"({int(now - last_err)}s ago)")
                if out["loop_state"] == "running" \
                        and out["last_tick_age_s"] is not None \
                        and out["last_tick_age_s"] > max(
                            3 * self.tick_seconds, self.tick_seconds + 60):
                    reasons.append(
                        f"tick loop stale: last tick "
                        f"{out['last_tick_age_s']}s ago")
                grace = float(getattr(self, "missed_grace_s",
                                      MISSED_GRACE_SECONDS))
                overdue = []
                for j in enabled:
                    nr = j.get("next_run")
                    if not nr or float(nr) >= now - grace:
                        continue
                    if j["id"] in getattr(self, "_active", {}):
                        continue
                    if j.get("depends_on"):
                        row = self._find(j["id"])
                        if row is not None and not \
                                self._dependency_state(row)["ok"]:
                            continue  # legitimately blocked
                    overdue.append({"name": j.get("name"),
                                    "overdue_s": int(now - float(nr))})
                out["overdue"] = overdue
                if overdue:
                    reasons.append(
                        f"{len(overdue)} job(s) overdue beyond the "
                        f"{int(grace)}s grace window")
                abandoned = self.total_abandoned_count()
                out["abandoned"] = abandoned
                if abandoned:
                    reasons.append(
                        f"{abandoned} abandoned worker(s) still alive")
                out["detached"] = {
                    "active": int(getattr(self, "_detached_active", 0)),
                    "cap": int(getattr(self, "detached_cap", 0) or 0),
                }
                stuck_claims = []
                if self.db is not None:
                    stale_s = float(getattr(
                        self, "claim_stale_after_s",
                        FIRING_CLAIM_STALE_AFTER_S) or 0.0)
                    for r in self.db.query(
                            "SELECT id, name, firing_claim FROM "
                            "schedule_jobs WHERE firing_claim IS NOT "
                            "NULL AND firing_claim != ''"):
                        try:
                            claimed_at = float(
                                str(r["firing_claim"]).rsplit(":", 1)[1])
                        except (ValueError, IndexError):
                            stuck_claims.append(r.get("name"))
                            continue
                        if stale_s > 0 and now - claimed_at > stale_s \
                                and r["id"] not in getattr(
                                    self, "_active", {}):
                            stuck_claims.append(r.get("name"))
                out["stuck_claims"] = stuck_claims
                if stuck_claims:
                    reasons.append(
                        f"{len(stuck_claims)} stuck firing claim(s): "
                        + ", ".join(str(x) for x in stuck_claims[:5]))
                if self.db is not None:
                    row = self.db.query_one(
                        "SELECT COUNT(*) AS n FROM schedule_runs "
                        "WHERE status = 'interrupted' AND "
                        "started_at > ?", (now - 86400,))
                    out["interrupted_24h"] = int((row or {}).get("n") or 0)
            except Exception as exc:  # noqa: BLE001
                record_failure("scheduler.health_verdict", exc)
                reasons.append(f"health verdict probe failed: {exc}")
            out["failing"] = [
                {"name": j.get("name"), "id": j.get("id"),
                 "retry_count": j.get("retry_count", 0),
                 "last_result": str(j.get("last_result") or "")[:160]}
                for j in jobs
                if str(j.get("last_result") or "").startswith("job failed")
                or j.get("retry_count")]
            out["dead_jobs"] = [
                {"name": j.get("name"), "id": j.get("id"),
                 "kind": j.get("kind")}
                for j in jobs
                if (j.get("enabled") and not j.get("next_run"))
                or (not j.get("enabled") and j.get("kind") == "at"
                    and j.get("next_run")
                    and float(j["next_run"]) <= now
                    and str(j.get("last_result") or "").startswith("job failed"))]
            if out["failing"]:
                reasons.append(f"{len(out['failing'])} job(s) failing/retrying")
            # Unification (games-classes slice 2): the retired legacy
            # store must be visibly empty — live rows there never fire,
            # so a count here is a health fact on every surface (chat /
            # CLI / brain tool all read this dict). A note, not a
            # reason: the rows are reported, not hidden, and
            # `nm schedule migrate` is the fix.
            try:
                from ..scheduler.migration import legacy_store_status

                out["legacy_store"] = legacy_store_status(self.db)
                live_legacy = int(
                    out["legacy_store"].get("live_rows") or 0)
                if live_legacy:
                    out["notes"].append(
                        f"legacy scheduler store still holds {live_legacy} "
                        "live job(s) that never fire — run "
                        "`nm schedule migrate`")
            except Exception as exc:  # noqa: BLE001 - probe is best-effort
                record_failure("scheduler.health_legacy_store", exc)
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

    def _loop(self, generation: int | None = None,
              catch_up: bool = False,
              catch_up_max_age_hours: float = 24.0) -> None:
        if generation is None:
            generation = getattr(self, "_generation", 0)
        if catch_up and generation == getattr(self, "_generation", 0):
            try:
                caught = self.catch_up_on_startup(
                    max_age_hours=catch_up_max_age_hours)
                if caught:
                    _log.info("scheduler caught up %d missed job(s)",
                              len(caught))
            except Exception:  # noqa: BLE001
                _log.exception("scheduler catch-up failed")
        while not self._stop.is_set() \
                and generation == getattr(self, "_generation", 0):
            # Wave 44: fixed-period loop.  The old shape slept a
            # full tick_seconds *after* each tick, so the real
            # period was tick_duration + tick_seconds and due-job
            # latency drifted by however long ticks took.  Anchor
            # the next tick to this tick's start; an overrunning
            # tick is followed immediately (one catch-up, never a
            # burst of backdated ticks).
            tick_started = time.monotonic()
            try:
                self.tick()
            except Exception:  # noqa: BLE001 - the loop must outlive any tick bug
                self._tick_errors = getattr(self, "_tick_errors", 0) + 1
                self._last_tick_error_at = time.time()
                _log.exception("scheduler tick crashed")
            remaining = self.tick_seconds - (
                time.monotonic() - tick_started)
            if remaining > 0:
                self._stop.wait(remaining)

    # ── formatting ───────────────────────────────────────────────────────────
    def _format_job(self, row: dict[str, Any]) -> dict[str, Any]:
        spec = row.get("spec", "")
        if row.get("kind") == "every" and spec:
            value = float(spec)  # corrupt spec raises; list_jobs guards
            label = (f"{value:.10f}".rstrip("0").rstrip(".")
                     if value % 1 else str(int(value)))
            spec = f"every {label}s"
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
            "detached": bool(int(row.get("detached") or 0)),
            "alert_on": str(row.get("alert_on") or "exhaustion"),
            "retry_floor": int(row.get("retry_floor") or 0),
            "detached_retry": bool(int(row.get("detached_retry", 1)
                                       or 0))
            if row.get("detached_retry") is not None else True,
            "depends_freshness_s": float(
                row.get("depends_freshness_s") or 0.0),
            "enable_missed": str(row.get("enable_missed")
                                 or "recompute"),
            "blackout_oneshot": str(row.get("blackout_oneshot")
                                    or "defer"),
            "dst_gap": str(row.get("dst_gap") or "skip"),
            "rrule_month_end": str(row.get("rrule_month_end")
                                   or "clamp"),
            "routine_mode": _payload_field(row, "routine_mode"),
            "routine_path_scope": _payload_field(
                row, "routine_path_scope") or [],
            "routine_ttl_s": _payload_field(row, "routine_ttl_s"),
            "routine_max_uses": _payload_field(row, "routine_max_uses"),
            "dependency": (self._dependency_state(row)
                           if _parse_depends(row.get("depends_on"))
                           else {"ok": True, "blocked": False,
                                 "missing": [], "detail": "none"}),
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
            job = sched.ensure_job(name, spec, "tool",
                                   {"tool": "memory",
                                    "args": {"action": action}})
            out[name] = {
                "scheduled": job.get("status") == "created",
                "already_scheduled": job.get("status") != "created",
                "status": job.get("status"), "job_id": job.get("id")}
            _log.info("scheduled persona job: %s", name)
        except Exception as exc:  # noqa: BLE001
            out[name] = {"error": str(exc)}
    return out

