"""One scheduler, four views, one store.

Consolidation for the four time systems that previously each kept
their own timing:

* ``nomorals.scheduler`` (user-facing cron / reminders / event hooks)
* ``nomorals.agents.scheduler`` (agent-internal jobs: every / daily /
  cron / rrule / one-shot)
* ``nomorals.missions.runner`` (mission scheduling: steps queued,
  schedule-to-start timeouts)
* ``nomorals.autonomy.idle`` (idle-stage ticks that unlock maintenance)

Those four stay as they are (facades preserve their existing APIs).
This module is the *single* store + *single* ``next_run()`` they can
all converge on: one JSON job store, one recurrence computation, and
four read-only views (cron / interval / mission / organ-tick) that all
derive from the same rows, so the views can never disagree about when
a job fires next.

Unification note (games-classes slice 2): this is a VIEW library,
not a production job store. The ONE production store is the canonical
agent scheduler's ``schedule_jobs`` table; nothing in production
constructs this class with a store path or drives its ``due_jobs``.
Keep it for the timing math, the views, and the facade's
compatibility backend — do not install production jobs here.

Design rules:

* **One store.** Jobs live in one JSON file (atomic write: temp file
  in the same directory + fsync + rename). No second table, no second
  in-memory copy that can drift.
* **One ``next_run()``.** Every view calls the same
  :meth:`UnifiedScheduler.next_run`. A view is a filter over the store,
  never a recomputation.
* **Missed-run policy is per-job and explicit.** ``catch_up_once``
  (coalesce all missed firings into one run now), ``skip`` (advance
  past the missed firings without running), ``backfill`` (enumerate
  the missed firings, capped, so the caller can replay them in order).
  There is no implicit default that differs per view.
* **Jitter is decorrelated and bounded.** ``next = nominal +
  U(-jitter_frac, +jitter_frac) * period`` with ``jitter_frac`` default
  0.10 (±10%). The jitter is computed once, at schedule time, and
  stored — views read the stored value, so jitter can never make two
  views disagree. Jitter never pushes a firing into the past: the
  result is clamped to ``> now`` for a freshly computed next run, and
  the bound ``|jitter| <= jitter_frac * period`` always holds.
* **Recurrence is delegated, not re-implemented.** Cron math comes
  from :mod:`nomorals.scheduler.recurrence` (the calendar-grade engine
  the user-facing scheduler already uses). Import is lazy so this
  module stays importable standalone.

Job kinds: ``cron`` | ``interval`` | ``once`` | ``mission`` |
``organ_tick``. A ``mission`` / ``organ_tick`` job carries its
recurrence in ``recurrence`` (``{"type": "cron"|"interval"|"once",
"spec": ...}``) — a mission is a scheduled job with a plan, an organ
tick is a scheduled job with an organ name; neither gets its own
clock.
"""

from __future__ import annotations

import contextlib
import copy
import json
import math
import os
import random
import tempfile
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from ..core.limits import register_cap
from ..core.logging_setup import get_logger
from .failures import record_failure

_log = get_logger(__name__)

__all__ = [
    "JOB_KINDS",
    "MISSED_POLICIES",
    "DEFAULT_JITTER_FRAC",
    "MAX_BACKFILL",
    "UnifiedJob",
    "UnifiedScheduler",
    "apply_missed_policy",
    "decorrelated_jitter",
    "missed_firings",
    "next_occurrence",
]

#: Job kinds understood by the unified store.
JOB_KINDS = frozenset({"cron", "interval", "once", "mission", "organ_tick"})

#: Missed-run policies. ``catch_up_once`` = fire once now (coalesce);
#: ``skip`` = advance without firing; ``backfill`` = replay each missed
#: firing in order (capped at MAX_BACKFILL).
MISSED_POLICIES = frozenset({"catch_up_once", "skip", "backfill"})

#: Default decorrelated jitter: ±10% of the period.
DEFAULT_JITTER_FRAC = 0.10

#: Hard cap on backfilled firings — a job down for a year must not
#: replay a million runs. Registered cap (slice 32); 0 = unlimited
#: (missed_firings already treats cap <= 0 as unlimited).
MAX_BACKFILL = register_cap(
    "NM_SCHEDULER_MAX_BACKFILL", 100, area="scheduler",
    what="most missed firings replayed per backfill (0 = unlimited)")

#: Cron search horizon: the recurrence engine's exhaustive leap-cycle
#: bound (2930 days — a satisfiable cron fires within it, so a miss
#: proves the expression can never match).
_CRON_HORIZON_DAYS = 2930


def decorrelated_jitter(period_s: float, jitter_frac: float,
                        rng: random.Random | None = None, *,
                        allow_early: bool = False) -> float:
    """One decorrelated jitter draw.

    Default is delay-only, uniform in ``[0, frac*period]`` — a job
    never fires before its nominal time.  ``allow_early=True``
    restores the symmetric ``±frac*period`` draw.
    """
    frac = max(0.0, min(1.0, float(jitter_frac)))
    period = max(0.0, float(period_s))
    if frac == 0.0 or period == 0.0:
        return 0.0
    r = rng or random
    if allow_early:
        return r.uniform(-frac * period, frac * period)
    return r.uniform(0.0, frac * period)


def _jitter_for(job: UnifiedJob, nominal: float, at: float,
                rng: random.Random | None = None) -> float:
    """Stored next_run for a nominal occurrence, honouring the
    one-shot / allow-early jitter rules."""
    rtype = str(job.recurrence.get("type") or "").lower()
    if rtype == "once" and not job.jitter_one_shot:
        return nominal
    period = recurrence_period(job.recurrence, at, tz=job.timezone)
    value = nominal + decorrelated_jitter(
        period, job.jitter_frac, rng, allow_early=job.allow_early)
    if not job.allow_early and value < nominal:
        value = nominal
    return value


def _cron_next(expr: str, after_ts: float, tz: str = "") -> float | None:
    """Next cron firing strictly after ``after_ts`` (unix ts)."""
    from .recurrence import next_cron

    try:
        return next_cron(expr, datetime.fromtimestamp(after_ts), tz or "")
    except ValueError:
        return None


def _cron_period(expr: str, after_ts: float, tz: str = "") -> float:
    """Estimated cron period: gap between the next two firings."""
    first = _cron_next(expr, after_ts, tz)
    if first is None:
        return 3600.0
    second = _cron_next(expr, first, tz)
    if second is None or second <= first:
        return 3600.0
    return float(second - first)


def next_occurrence(recurrence: dict[str, Any], after_ts: float,
                    *, tz: str = "") -> float | None:
    """Next nominal (unjittered) occurrence strictly after ``after_ts``.

    ``recurrence`` is ``{"type": "cron", "spec": "<5-field>"}``,
    ``{"type": "interval", "spec": <seconds>}`` or
    ``{"type": "once", "spec": <unix ts>}``. Returns None when the
    series is exhausted (a one-shot in the past).
    """
    rtype = str((recurrence or {}).get("type") or "").lower()
    spec = (recurrence or {}).get("spec")
    if rtype == "cron":
        return _cron_next(str(spec or ""), after_ts, tz)
    if rtype == "interval":
        try:
            interval = float(spec)
        except (TypeError, ValueError):
            raise ValueError(f"bad interval spec: {spec!r}")
        if not math.isfinite(interval) or interval <= 0:
            # Silently clamping 0/-5 to a 1s hot loop is how a typo
            # becomes a CPU fire; refuse by name at schedule time.
            raise ValueError(
                f"interval spec must be > 0 seconds, got {spec!r}")
        # Phase-anchored: occurrences at ... anchor + k*interval.
        # Anchor defaults to 0 (epoch) unless the caller set one.
        anchor = float((recurrence or {}).get("anchor") or 0.0)
        if after_ts < anchor:
            return anchor
        k = math.floor((after_ts - anchor) / interval) + 1
        return anchor + k * interval
    if rtype == "once":
        try:
            at = float(spec)
        except (TypeError, ValueError):
            raise ValueError(f"bad once spec: {spec!r}")
        return at if at > after_ts else None
    raise ValueError(f"unknown recurrence type: {rtype!r}")


def recurrence_period(recurrence: dict[str, Any], after_ts: float,
                      *, tz: str = "") -> float:
    """Period (seconds) a jitter draw is scaled against."""
    rtype = str((recurrence or {}).get("type") or "").lower()
    if rtype == "interval":
        try:
            value = float((recurrence or {}).get("spec"))
            return value if math.isfinite(value) and value > 0 else 3600.0
        except (TypeError, ValueError):
            return 3600.0
    if rtype == "once":
        return 3600.0
    if rtype == "cron":
        return _cron_period(str((recurrence or {}).get("spec") or ""),
                             after_ts, tz)
    return 3600.0


@dataclass
class UnifiedJob:
    """One row in the unified store."""

    job_id: str
    name: str = ""
    kind: str = "cron"  # cron | interval | once | mission | organ_tick
    recurrence: dict[str, Any] = field(default_factory=dict)
    payload: dict[str, Any] = field(default_factory=dict)
    missed_policy: str = "catch_up_once"
    jitter_frac: float = DEFAULT_JITTER_FRAC
    timezone: str = ""
    enabled: bool = True
    next_run: float | None = None  # stored, already jittered
    last_run: float | None = None
    run_count: int = 0
    created_at: float = field(default_factory=time.time)
    # Mission view: the plan (list of steps) for mission jobs.
    plan: list[dict[str, Any]] = field(default_factory=list)
    # Organ-tick view: which organ this tick belongs to.
    organ: str = ""
    #: Jitter may fire before nominal only when explicitly allowed.
    allow_early: bool = False
    #: One-shots get no jitter unless explicitly enabled.
    jitter_one_shot: bool = False
    #: Dispatch priority (owner-direct/safety ride the reserved
    #: lane; background ages, never starves).
    priority: str = "scheduled"
    #: Claim lease fencing: token + time of the current claim.
    claim_token: str = ""
    claimed_at: float = 0.0

    def __post_init__(self) -> None:
        if self.kind not in JOB_KINDS:
            raise ValueError(
                f"kind must be one of {sorted(JOB_KINDS)}, got {self.kind!r}")
        if self.missed_policy not in MISSED_POLICIES:
            raise ValueError(
                f"missed_policy must be one of {sorted(MISSED_POLICIES)}, "
                f"got {self.missed_policy!r}")
        if not math.isfinite(float(self.jitter_frac)):
            raise ValueError(
                f"jitter_frac must be finite, got {self.jitter_frac!r}")
        self.jitter_frac = max(0.0, min(1.0, float(self.jitter_frac)))
        if self.next_run is not None and not math.isfinite(
                float(self.next_run)):
            raise ValueError(f"next_run must be finite, got "
                             f"{self.next_run!r}")
        if not self.recurrence:
            raise ValueError("recurrence is required (type + spec)")
        # Validate the recurrence eagerly — fail fast, not at 3am.
        # Cron recurrences go through validate_cron so a garbage,
        # impossible (never-matching), or bad-zone expression is
        # refused BY NAME at construction (= schedule time); the plain
        # next_occurrence probe would swallow the engine's ValueError
        # into a silently-dead job.
        if str(self.recurrence.get("type") or "").lower() == "cron":
            from .recurrence import validate_cron

            validate_cron(str(self.recurrence.get("spec") or ""),
                          self.timezone)
        else:
            next_occurrence(self.recurrence, self.created_at,
                            tz=self.timezone)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> UnifiedJob:
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in data.items() if k in known})


def _resolve_cap(cap: int | None) -> int:
    """Call-time resolution (slice 32): the old def-time defaults
    (``cap=MAX_BACKFILL``) froze the cap at import, so the env knob
    could never move it. ``None`` = the registered cap; an explicit
    0 still means unlimited (missed_firings treats cap <= 0 so)."""
    return MAX_BACKFILL if cap is None else int(cap)


def missed_firings(job: UnifiedJob, now: float,
                   *, cap: int | None = None) -> list[float]:
    # cap <= 0 means unlimited (user no-caps rule).
    """Nominal firing times in ``(last_run_or_creation, now]``.

    The missed set a ``backfill`` policy replays. For interval jobs
    this walks the phase grid; for cron jobs it walks the cron series
    (bounded by the recurrence engine's leap-cycle search horizon and
    by ``cap``). One-shot jobs have at most one missed firing.
    """
    start = job.last_run if job.last_run is not None else job.created_at
    # A firing exactly at creation is not "missed" — start strictly after.
    cap = _resolve_cap(cap)
    out: list[float] = []
    cursor = start
    while cap <= 0 or len(out) < int(cap):
        nxt = next_occurrence(job.recurrence, cursor, tz=job.timezone)
        if nxt is None or nxt > now:
            break
        out.append(nxt)
        cursor = nxt
        # One-shot: at most one occurrence, ever.
        if str(job.recurrence.get("type")) == "once":
            break
    return out


def apply_missed_policy(job: UnifiedJob, now: float,
                        *, cap: int | None = None,
                        mutate: bool = True) -> dict[str, Any]:
    """Apply ``job.missed_policy`` to a stale ``job.next_run``.

    Returns ``{"action": ..., "fire": [...], "next_run": ...}`` where
    ``action`` is one of ``fire_once`` / ``skipped`` / ``backfill`` /
    ``on_time`` and ``fire`` lists the nominal firing times the caller
    should execute (empty for ``skip`` / ``on_time``). The returned
    ``next_run`` is the job's new stored next run (jittered); the
    caller persists it via :meth:`UnifiedScheduler.save` / by mutating
    the job in place (this function mutates ``job.next_run`` /
    ``job.last_run`` so the store and the decision cannot diverge).

    Honouring the policy:

    * ``catch_up_once`` — fire exactly once now, no matter how many
      periods were missed (coalesce), then reschedule from ``now``.
    * ``skip`` — fire nothing, reschedule from ``now``.
    * ``backfill`` — fire each missed nominal time in order (capped),
      then reschedule from ``now``.
    * Not stale (``next_run`` in the future) → ``on_time``, no change.
    """
    if not mutate:
        # Pure-read verdict on a copy: views/peeks never consume.
        return apply_missed_policy(copy.deepcopy(job), now, cap=cap,
                                   mutate=True)
    if job.next_run is not None and job.next_run > now:
        return {"action": "on_time", "fire": [], "next_run": job.next_run,
                "missed_count": 0, "coalesced": 0, "skipped_count": 0,
                "truncated": 0, "truncated_unknown": False}
    missed = missed_firings(job, now, cap=cap)
    policy = job.missed_policy
    # Honest accounting: firings beyond the backfill cap, and
    # coalesced/skipped firings, are COUNTED in the verdict —
    # never silently dropped while the verdict reads clean.
    cap_value = _resolve_cap(cap)
    truncated = 0
    if policy == "backfill" and cap_value > 0 and len(missed) >= cap_value:
        # Probe one past the cap to learn whether more were owed.
        probe = missed_firings(job, now, cap=cap_value + 1)
        truncated = max(0, len(probe) - len(missed))
        if len(probe) > cap_value:
            truncated = -1  # at least one more; exact count unknown
    if policy == "catch_up_once":
        fire = [now] if missed else []
        action = "fire_once" if fire else "on_time"
    elif policy == "skip":
        fire, action = [], "skipped"
    elif policy == "backfill":
        fire, action = list(missed), "backfill" if missed else "on_time"
    else:  # pragma: no cover - validated in __post_init__
        raise ValueError(f"unknown missed_policy: {policy!r}")
    coalesced = (max(0, len(missed) - 1)
                 if policy == "catch_up_once" else 0)
    skipped_count = len(missed) if policy == "skip" else 0
    # Reschedule from now (not from the missed firing): the next nominal
    # occurrence after now, plus one fresh decorrelated jitter draw.
    # Jitter here is bounded by construction (see decorrelated_jitter).
    nominal = next_occurrence(job.recurrence, now, tz=job.timezone)
    if nominal is None:
        job.next_run = None
        job.enabled = False
    else:
        job.next_run = _jitter_for(job, nominal, now)
        if job.next_run <= now:
            job.next_run = now + 1.0
    if fire:
        job.last_run = fire[-1]
    elif policy == "skip" and missed:
        # Advance the missed watermark so the same firings are not
        # re-decided (and re-counted) on every later peek.
        job.last_run = missed[-1]
    return {"action": action, "fire": fire, "next_run": job.next_run,
            "missed_count": len(missed), "coalesced": coalesced,
            "skipped_count": skipped_count,
            "truncated": truncated,
            "truncated_unknown": truncated < 0}


class UnifiedScheduler:
    """One scheduler, four views, one JSON store.

    Usage::

        sched = UnifiedScheduler(Path("jobs.json"))
        sched.add_job(UnifiedJob(job_id="daily", kind="cron",
            recurrence={"type": "cron", "spec": "0 9 * * *"}))
        sched.next_run("daily")          # single source of truth
        sched.cron_view()                # [{"job_id": ..., "next_run": ...}]
        sched.interval_view()            # same next_run for interval jobs
        sched.mission_view()             # missions, with plans
        sched.organ_tick_view()          # organ ticks, with organ names
        sched.save()                     # atomic JSON persist
    """

    def __init__(self, store_path: str | Path | None = None,
                 *, jobs: list[UnifiedJob] | None = None,
                 persist_due_decisions: bool = True,
                 backfill_cap: int | None = None,
                 on_duplicate: str = "error") -> None:
        # H-9, both options (new user rule): ``persist_due_decisions``
        # (default True) persists UnifiedScheduler decisions made by
        # ``due_jobs(mode="claim")`` via ``save()``; False keeps the
        # old pure-calculator behaviour (decisions in memory only,
        # caller persists). A bare ``due_jobs()`` is a pure peek
        # (scheduler merge edaa14d) — it makes no decision, so there
        # is nothing for the flag to persist. The canonical executor
        # remains the agent Scheduler
        # (``nomorals/agents/scheduler.py``); this class is
        # the timing store + views that delegate to it via the facade.
        self.persist_due_decisions = bool(persist_due_decisions)
        #: backfill cap; 0 = unlimited. None = the registered cap
        #: (call-time resolution, slice 32 — see _resolve_cap).
        self.backfill_cap = _resolve_cap(backfill_cap)
        if on_duplicate not in ("error", "keep_first", "keep_last"):
            raise ValueError(
                "on_duplicate must be error|keep_first|keep_last")
        self.on_duplicate = on_duplicate
        self.duplicate_ids: list[str] = []
        self.invalid_jobs: list[dict[str, Any]] = []
        self.load_error: str | None = None
        self.quarantined_path: Path | None = None
        self.store_path = Path(store_path) if store_path else None
        self._lock = threading.RLock()
        self._instance_id = f"view-{uuid.uuid4().hex[:8]}"
        self._jobs: dict[str, UnifiedJob] = {}
        if jobs:
            for job in jobs:
                if job.job_id in self._jobs:
                    self.duplicate_ids.append(job.job_id)
                    if on_duplicate == "error":
                        raise ValueError(
                            f"duplicate job_id {job.job_id!r}")
                    if on_duplicate == "keep_first":
                        continue
                self._jobs[job.job_id] = job
        if self.store_path is not None and self.store_path.exists():
            # Merge, never replace: jobs passed in the constructor
            # are not silently discarded because a store exists.
            seeded = dict(self._jobs)
            self.load()
            for job_id, job in seeded.items():
                if job_id in self._jobs:
                    self.duplicate_ids.append(job_id)
                    if on_duplicate == "error":
                        raise ValueError(
                            f"duplicate job_id {job_id!r}")
                    if on_duplicate == "keep_first":
                        self._jobs[job_id] = job
                else:
                    self._jobs[job_id] = job

    # ── store ────────────────────────────────────────────────────────

    def load(self) -> None:
        """Load jobs from the JSON store (replaces in-memory state).

        A corrupt store never crashes construction: the file is
        quarantined (renamed aside), valid rows still load, and the
        damage is surfaced via ``load_error`` / ``quarantined_path``
        / ``invalid_jobs`` / ``duplicate_ids`` and :meth:`health`.
        """
        if self.store_path is None or not self.store_path.exists():
            return
        try:
            raw = json.loads(self.store_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict) or not isinstance(
                    raw.get("jobs"), list):
                raise ValueError("store is not {jobs: [...]}")
        except Exception as exc:  # noqa: BLE001 - quarantine, don't crash
            self.load_error = f"{type(exc).__name__}: {exc}"
            record_failure("unified_scheduler.load", exc)
            stamp = time.strftime("%Y%m%d%H%M%S")
            target = self.store_path.with_name(
                f"{self.store_path.name}.corrupt-{stamp}")
            try:
                os.replace(self.store_path, target)
                self.quarantined_path = target
            except OSError as exc2:  # noqa: BLE001
                record_failure("unified_scheduler.quarantine", exc2)
            self._jobs = {}
            return
        jobs: dict[str, UnifiedJob] = {}
        for entry in raw["jobs"]:
            try:
                if not isinstance(entry, dict) or not entry.get("job_id"):
                    raise ValueError("job row missing job_id")
                job = UnifiedJob.from_dict(entry)
            except Exception as exc:  # noqa: BLE001
                self.invalid_jobs.append(
                    {"job": entry, "error": f"{type(exc).__name__}: {exc}"})
                continue
            if job.job_id in jobs:
                self.duplicate_ids.append(job.job_id)
                if self.on_duplicate == "keep_last":
                    jobs[job.job_id] = job
                continue
            jobs[job.job_id] = job
        self._jobs = jobs

    def health(self) -> dict[str, Any]:
        """Store health: load damage and duplicates are visible."""
        reasons = []
        if self.load_error:
            reasons.append(f"store quarantined: {self.load_error}")
        if self.duplicate_ids:
            reasons.append(
                f"duplicate job ids: {sorted(set(self.duplicate_ids))}")
        if self.invalid_jobs:
            reasons.append(f"{len(self.invalid_jobs)} invalid job row(s)")
        return {"ok": not reasons, "reasons": reasons,
                "jobs": len(self._jobs),
                "duplicate_ids": list(self.duplicate_ids),
                "invalid_jobs": list(self.invalid_jobs),
                "load_error": self.load_error,
                "quarantined_path": (str(self.quarantined_path)
                                     if self.quarantined_path else None)}

    def save(self) -> Path | None:
        """Persist jobs as JSON (atomic: temp + fsync + rename)."""
        if self.store_path is None:
            return None
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"version": 1,
                   "jobs": [j.to_dict() for j in self._jobs.values()],
                   "saved_at": time.time()}
        fd, tmp = tempfile.mkstemp(
            dir=str(self.store_path.parent),
            prefix=self.store_path.name + ".", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, indent=2, sort_keys=True)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.store_path)
            # fsync the directory so the rename itself is durable.
            try:
                dfd = os.open(str(self.store_path.parent), os.O_RDONLY)
                try:
                    os.fsync(dfd)
                finally:
                    os.close(dfd)
            except OSError as exc:  # pragma: no cover - platform without dir fsync
                record_failure("unified_scheduler.save", exc)
        except BaseException:  # noqa: BLE001 — cleanup, then re-raise
            # Deliberate catch-all: the store write is atomic via
            # tmp+rename; any failure or interrupt before the rename
            # must remove the temp file before propagating, or every
            # interrupted save litters the store directory.
            with __import__("contextlib").suppress(OSError):
                os.unlink(tmp)
            raise
        return self.store_path

    @contextlib.contextmanager
    def _file_lock(self):
        """Cross-process lock on the store (claim fencing): two
        instances sharing one JSON store must not both claim the
        same firing or clobber each other's saves."""
        if self.store_path is None:
            yield
            return
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = self.store_path.with_suffix(
            self.store_path.suffix + ".lock")
        fh = None
        try:
            fh = open(lock_path, "a+")
            try:
                import fcntl
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            except Exception:  # noqa: BLE001 - token fencing remains
                pass
            yield
        finally:
            if fh is not None:
                try:
                    import fcntl
                    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
                except Exception:  # noqa: BLE001
                    pass
                fh.close()

    def _record_learning(self, action: str, success: bool, *,
                         detail: str = "",
                         status: str | None = None) -> None:
        try:
            from .department import record_scheduler_outcome
            record_scheduler_outcome(action, success, detail=detail,
                                     status=status)
        except Exception:  # noqa: BLE001 - fail-open learning
            _log.debug("scheduler learning record failed",
                       exc_info=True)

    # ── jobs ─────────────────────────────────────────────────────────

    def add_job(self, job: UnifiedJob, *,
                now: float | None = None,
                rng: random.Random | None = None) -> UnifiedJob:
        """Add a job; computes + stores its first jittered ``next_run``.

        ``now`` is injectable for tests; ``rng`` seeds the first jitter
        draw (default: system randomness). A one-shot already in the
        past is refused by name (silently disabling it would record
        a schedule that can never fire as if it were live). When a
        store is attached, persistence failure rolls the add back
        and raises — success is never claimed for an undurable job.
        """
        with self._lock, self._file_lock():
            if self.store_path is not None and self.store_path.exists():
                seeded = dict(self._jobs)
                self.load()
                for jid, seeded_job in seeded.items():
                    self._jobs.setdefault(jid, seeded_job)
            if job.job_id in self._jobs:
                raise ValueError(f"job_id {job.job_id!r} already exists")
            at = now if now is not None else time.time()
            if job.next_run is None:
                nominal = next_occurrence(job.recurrence, at,
                                          tz=job.timezone)
                if nominal is None:
                    raise ValueError(
                        f"job {job.job_id!r} has no future occurrence "
                        f"(recurrence {job.recurrence!r} exhausted / "
                        "one-shot in the past) — refusing to store a "
                        "dead schedule")
                job.next_run = _jitter_for(job, nominal, at, rng)
                if job.next_run <= at and not job.allow_early:
                    job.next_run = at + 1.0
            self._jobs[job.job_id] = job
            if self.store_path is not None:
                try:
                    self.save()
                except Exception as exc:
                    self._jobs.pop(job.job_id, None)
                    record_failure("unified_scheduler.add_job_save", exc)
                    raise
            self._record_learning("view_add_job", True,
                                  detail=f"job {job.job_id} added")
            return job

    def _save_best_effort(self, what: str) -> None:
        if self.store_path is None:
            return
        try:
            self.save()
        except Exception as exc:  # noqa: BLE001
            record_failure(f"unified_scheduler.{what}_save", exc)

    def remove_job(self, job_id: str) -> bool:
        removed = self._jobs.pop(job_id, None) is not None
        if removed:
            self._save_best_effort("remove_job")
        return removed

    def get_job(self, job_id: str) -> UnifiedJob | None:
        return self._jobs.get(job_id)

    def list_jobs(self) -> list[UnifiedJob]:
        return list(self._jobs.values())

    # ── the one next_run ─────────────────────────────────────────────

    def next_run(self, job_id: str, *,
                 now: float | None = None,
                 mode: str = "peek") -> float | None:
        """When ``job_id`` fires next.

        ``mode="peek"`` (default) is a pure read: the stored value,
        even when stale — views never consume a firing.
        ``mode="claim"`` applies the missed-run policy, advances
        the stored value and persists it.
        """
        if mode not in ("peek", "claim"):
            raise ValueError("mode must be peek|claim")
        job = self._jobs.get(job_id)
        if job is None:
            raise KeyError(f"unknown job: {job_id!r}")
        if mode == "peek":
            return job.next_run
        at = now if now is not None else time.time()
        if job.next_run is not None and job.next_run > at:
            return job.next_run
        decision = apply_missed_policy(job, at, cap=self.backfill_cap)
        self._save_best_effort("next_run_claim")
        return decision["next_run"]

    # ── four views — filters over the one store, one next_run ────────

    def _view_row(self, job: UnifiedJob, *,
                  now: float | None = None) -> dict[str, Any]:
        row: dict[str, Any] = {
            "job_id": job.job_id,
            "name": job.name,
            "kind": job.kind,
            "missed_policy": job.missed_policy,
            "enabled": job.enabled,
            "next_run": self.next_run(job.job_id, now=now),
            "last_run": job.last_run,
            "run_count": job.run_count,
        }
        if job.kind == "mission":
            row["plan"] = job.plan
        if job.kind == "organ_tick":
            row["organ"] = job.organ
        return row

    def cron_view(self, *, now: float | None = None) -> list[dict[str, Any]]:
        """Cron-kind jobs (user cron + agent cron + daily), by next run."""
        rows = [self._view_row(j, now=now) for j in self._jobs.values()
                if j.kind == "cron" and j.enabled]
        return sorted(rows, key=lambda r: (r["next_run"] is None,
                                            r["next_run"] or 0.0))

    def interval_view(self, *, now: float | None = None) -> list[dict[str, Any]]:
        """Interval-kind jobs (``every N seconds``), by next run."""
        rows = [self._view_row(j, now=now) for j in self._jobs.values()
                if j.kind == "interval" and j.enabled]
        return sorted(rows, key=lambda r: (r["next_run"] is None,
                                            r["next_run"] or 0.0))

    def mission_view(self, *, now: float | None = None) -> list[dict[str, Any]]:
        """Mission jobs: scheduled work with a plan, by next run."""
        rows = [self._view_row(j, now=now) for j in self._jobs.values()
                if j.kind == "mission" and j.enabled]
        return sorted(rows, key=lambda r: (r["next_run"] is None,
                                            r["next_run"] or 0.0))

    def organ_tick_view(self, *, now: float | None = None) -> list[dict[str, Any]]:
        """Organ-tick jobs (idle / presence / heartbeat ticks), by next run."""
        rows = [self._view_row(j, now=now) for j in self._jobs.values()
                if j.kind == "organ_tick" and j.enabled]
        return sorted(rows, key=lambda r: (r["next_run"] is None,
                                            r["next_run"] or 0.0))

    # ── due / advance ────────────────────────────────────────────────

    def due_jobs(self, *, now: float | None = None,
                 mode: str = "peek",
                 claim_ttl_s: float = 300.0) -> list[dict[str, Any]]:
        """Jobs due at ``now``, with missed-policy verdicts, oldest
        first (fairness: no job starves behind dict order).

        ``mode="peek"`` (default) is a pure read — verdicts are
        computed on copies and nothing advances until the caller
        executes and calls :meth:`mark_fired`. ``mode="claim"``
        applies the policy, advances, stamps a claim token (lease
        fencing) and persists before execution; the verdict carries
        ``claim_token`` and :meth:`mark_fired` with that token is
        the fenced completion. A job under a live claim from
        another instance is not re-claimed.
        """
        if mode not in ("peek", "claim"):
            raise ValueError("mode must be peek|claim")
        at = now if now is not None else time.time()
        with self._lock, self._file_lock():
            if mode == "claim" and self.store_path is not None \
                    and self.store_path.exists():
                seeded = dict(self._jobs)
                self.load()
                for jid, seeded_job in seeded.items():
                    self._jobs.setdefault(jid, seeded_job)
            out: list[dict[str, Any]] = []
            due = [j for j in self._jobs.values()
                   if j.enabled and j.next_run is not None
                   and j.next_run <= at]
            due.sort(key=lambda j: (float(j.next_run or 0), j.job_id))
            for job in due:
                if mode == "claim" and job.claim_token and \
                        claim_ttl_s > 0 and \
                        at - float(job.claimed_at or 0) < claim_ttl_s:
                    continue  # live lease elsewhere
                verdict = apply_missed_policy(
                    job, at, cap=self.backfill_cap,
                    mutate=(mode == "claim"))
                entry = {"job": job, **verdict}
                if mode == "claim":
                    job.claim_token = (
                        f"{self._instance_id}:{uuid.uuid4().hex[:12]}")
                    job.claimed_at = at
                    entry["claim_token"] = job.claim_token
                out.append(entry)
            if out and mode == "claim" and self.persist_due_decisions \
                    and self.store_path is not None:
                try:
                    self.save()
                except Exception as exc:  # noqa: BLE001
                    record_failure("unified_scheduler.due_jobs_save", exc)
                    raise
            return out

    def mark_fired(self, job_id: str, *, now: float | None = None,
                   advance: bool = True,
                   claim_token: str | None = None) -> bool:
        """Record a firing and (by default) advance the schedule to
        the next occurrence after the firing; persists. One-shots
        disable. ``advance=False`` only records last_run/count.

        With ``claim_token`` the write is fenced: a stale executor
        whose lease was reclaimed cannot advance the schedule a
        second time (returns False, writes nothing). Without a
        token the legacy unfenced path applies. Returns whether
        the firing was recorded.
        """
        with self._lock, self._file_lock():
            if claim_token is not None and self.store_path is not None \
                    and self.store_path.exists():
                seeded = dict(self._jobs)
                self.load()
                for jid, seeded_job in seeded.items():
                    self._jobs.setdefault(jid, seeded_job)
            job = self._jobs.get(job_id)
            if job is None:
                raise KeyError(f"unknown job: {job_id!r}")
            if claim_token is not None and \
                    job.claim_token != claim_token:
                self._record_learning(
                    "view_mark_fired", False, status="denied",
                    detail=f"stale claim token for {job_id}")
                return False
            at = now if now is not None else time.time()
            job.last_run = at
            job.run_count += 1
            job.claim_token = ""
            job.claimed_at = 0.0
            if advance:
                nominal = next_occurrence(job.recurrence, at,
                                          tz=job.timezone)
                if nominal is None:
                    job.next_run = None
                    job.enabled = False
                else:
                    job.next_run = _jitter_for(job, nominal, at)
                    if job.next_run <= at and not job.allow_early:
                        job.next_run = at + 1.0
            if self.store_path is not None:
                try:
                    self.save()
                except Exception as exc:  # noqa: BLE001
                    record_failure(
                        "unified_scheduler.mark_fired_save", exc)
                    raise
            self._record_learning("view_mark_fired", True,
                                  detail=f"job {job_id} fired")
            return True
