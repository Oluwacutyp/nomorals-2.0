"""SchedulerView: read/timing projection over the canonical scheduler.

Wave-15 fold: the class formerly named ``UnifiedScheduler`` here is
renamed :class:`SchedulerView` — ``UnifiedScheduler`` is now only a
back-compat alias, so the name no longer collides with
``nomorals.autonomy.unified.UnifiedScheduler`` (the autonomy loop's
own scheduler, a different system).

The ONE production job store and firing truth is the canonical agent
scheduler (``nomorals.agents.scheduler`` — ``schedule_jobs`` /
``schedule_runs``, atomic firing claim, missed-fire / overlap / retry
policies). When a canonical scheduler is attached
(``SchedulerView(canonical=...)`` / :meth:`SchedulerView.attach_canonical`,
which is what :class:`nomorals.scheduler.facade.SchedulerFacade` does
whenever an agent scheduler is injected), this view is a pure
projection of canonical job state:

* ``list_jobs`` / ``get_job`` / ``next_run`` / the four views derive
  from canonical rows — the local JSON store is not consulted;
* ``add_job`` / ``remove_job`` emit / remove canonical jobs;
* ``due_jobs(mode="peek")`` derives its verdict from the canonical
  row's ``next_run`` + ``missed_fire_policy`` (+ grace) — it mints no
  claim token and applies no second missed-fire regime;
* ``due_jobs(mode="claim")`` / ``next_run(mode="claim")`` delegate
  firing to the canonical ``tick()`` (claim fencing, missed-fire,
  overlap, blackout and retry decisions are canonical's alone);
* ``mark_fired`` delegates to canonical ``run_now(consume=...)``; a
  supplied claim token is only *checked against* canonical claim
  state when the row exposes it, never fenced by a second regime.

Without a canonical scheduler attached the class remains the
standalone timing-math library it always was (one JSON store, one
``next_run()``, missed-policy arithmetic, four views) for tests,
department self-proofs and offline what-if computation. That mode
decides nothing in production: nothing ticks it, and the facade only
uses it when no canonical scheduler was injected. The pure functions
(:func:`next_occurrence`, :func:`missed_firings`,
:func:`apply_missed_policy`, :func:`decorrelated_jitter`) stay as
timing math; in projection mode they are not a firing regime.

Design rules:

* **One store.** Jobs live in one JSON file (atomic write: temp file
  in the same directory + fsync + rename). No second table, no second
  in-memory copy that can drift.
* **One ``next_run()``.** Every view calls the same
  :meth:`SchedulerView.next_run`. A view is a filter over the store,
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
    "SchedulerViewJob",
    "SchedulerView",
    "UnifiedScheduler",  # back-compat alias of SchedulerView
    "apply_missed_policy",
    "canonical_missed_policy",
    "decorrelated_jitter",
    "missed_firings",
    "next_occurrence",
    "recurrence_to_canonical_spec",
    "view_missed_policy",
]

#: Canonical ``missed_fire_policy`` values (agents.scheduler). The
#: view's richer standalone vocabulary maps onto these when a job is
#: emitted onto the canonical store; canonical has no backfill
#: replay, so ``backfill`` coalesces to ``fire_now`` there (the
#: original view policy is preserved in the emitted job's name
#: provenance / payload metadata, and the mapping is reported, never
#: silent — see SchedulerView.add_job's ``canonical_missed_policy``).
CANONICAL_MISSED_POLICIES = frozenset({"fire_now", "skip", "next_only"})

_VIEW_TO_CANONICAL_MISSED = {
    "catch_up_once": "fire_now",
    "backfill": "fire_now",  # canonical coalesces; no replay regime
    "skip": "skip",
}
_CANONICAL_TO_VIEW_MISSED = {
    "fire_now": "catch_up_once",
    "skip": "skip",
    "next_only": "skip",  # skip the missed firing, fire the next grid slot
}


def canonical_missed_policy(view_policy: str) -> str:
    """Map a view missed policy onto the canonical vocabulary."""
    policy = str(view_policy or "").strip().lower()
    if policy in CANONICAL_MISSED_POLICIES:
        return policy
    try:
        return _VIEW_TO_CANONICAL_MISSED[policy]
    except KeyError:
        raise ValueError(
            f"unknown missed policy {view_policy!r} — want one of "
            f"{sorted(set(_VIEW_TO_CANONICAL_MISSED) | CANONICAL_MISSED_POLICIES)}"
        ) from None


def view_missed_policy(canonical_policy: str) -> str:
    """Map a canonical missed-fire policy onto the view vocabulary."""
    policy = str(canonical_policy or "").strip().lower()
    if policy in _VIEW_TO_CANONICAL_MISSED:
        return policy
    return _CANONICAL_TO_VIEW_MISSED.get(policy, "catch_up_once")


def recurrence_to_canonical_spec(recurrence: dict[str, Any]) -> str:
    """Render a view recurrence as a canonical scheduler spec string.

    ``cron`` -> ``cron <expr>``; ``interval`` -> ``every <n>s``;
    ``once`` -> ``at <ISO-8601 UTC>`` (microsecond-faithful: the
    canonical parser reads offset-aware ISO timestamps). Mission /
    organ-tick jobs carry one of those recurrences, so they render
    the same way — kind is provenance, not a second clock.
    """
    rtype = str((recurrence or {}).get("type") or "").lower()
    spec = (recurrence or {}).get("spec")
    if rtype == "cron":
        return f"cron {str(spec or '').strip()}"
    if rtype == "interval":
        seconds = float(spec)
        label = (f"{seconds:.10f}".rstrip("0").rstrip(".")
                 if seconds % 1 else str(int(seconds)))
        return f"every {label}s"
    if rtype == "once":
        from datetime import timezone as _tz
        at = datetime.fromtimestamp(float(spec), tz=_tz.utc)
        return "at " + at.isoformat()
    raise ValueError(
        f"recurrence type {rtype!r} has no canonical spec rendering")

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
    caller persists it via :meth:`SchedulerView.save` / by mutating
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


class SchedulerView:
    """Read/timing projection over the canonical scheduler.

    Projection mode (production)::

        view = SchedulerView(canonical=agent_scheduler)
        view.add_job(UnifiedJob(job_id="daily", kind="cron",
            recurrence={"type": "cron", "spec": "0 9 * * *"},
            payload={"tool": "digest", "args": {}}))  # canonical job
        view.next_run("daily")   # canonical row's next_run
        view.cron_view()         # derived from canonical rows
        view.due_jobs()          # peek verdicts from canonical state
        view.due_jobs(mode="claim")  # delegates firing to canonical tick

    Standalone mode (no canonical attached) keeps the timing-math
    library behaviour: one JSON store + four views, for tests and
    offline computation. It is not a production firing regime.
    """

    def __init__(self, store_path: str | Path | None = None,
                 *, jobs: list[UnifiedJob] | None = None,
                 persist_due_decisions: bool = True,
                 backfill_cap: int | None = None,
                 on_duplicate: str = "error",
                 canonical: Any | None = None,
                 agent_scheduler: Any | None = None) -> None:
        #: Canonical scheduler this view projects (None = standalone
        #: timing-math mode). ``agent_scheduler=`` is an alias.
        self._canonical = canonical if canonical is not None \
            else agent_scheduler
        # H-9, both options (new user rule): ``persist_due_decisions``
        # (default True) persists SchedulerView decisions made by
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

    # ── canonical projection ─────────────────────────────────────────

    @property
    def canonical(self) -> Any | None:
        """The attached canonical scheduler, or None (standalone)."""
        return self._canonical

    @property
    def is_projection(self) -> bool:
        """True when deriving from canonical state (production mode)."""
        return self._canonical is not None

    def attach_canonical(self, scheduler: Any) -> SchedulerView:
        """Attach (or replace) the canonical scheduler; returns self.

        From this point every read derives from canonical rows and
        every firing/claim/missed-fire decision is canonical's. The
        standalone store, if any, is left untouched on disk — it is
        simply no longer consulted.
        """
        if scheduler is None:
            raise ValueError("attach_canonical needs a scheduler")
        self._canonical = scheduler
        return self

    def detach_canonical(self) -> Any | None:
        """Return to standalone timing-math mode (owner override)."""
        previous, self._canonical = self._canonical, None
        return previous

    def _canonical_rows(self) -> list[dict[str, Any]]:
        rows = self._canonical.list_jobs() or []
        out: list[dict[str, Any]] = []
        for row in rows:
            if isinstance(row, dict):
                out.append(row)
            else:  # duck-typed row objects
                out.append({k: getattr(row, k, None) for k in (
                    "id", "name", "kind", "spec", "payload_kind",
                    "payload", "enabled", "next_run", "last_run",
                    "missed_fire_policy", "overlap_policy", "timezone",
                    "firing_claim")})
        return out

    @staticmethod
    def _view_name(job: UnifiedJob) -> str:
        """Canonical name for a view-emitted job: provenance + kind +
        job_id, mirroring the trigger engine's ``trigger:<id>``.
        The kind segment is how mission/organ-tick classification
        survives projection (canonical list rows do not expose the
        payload, so plan/organ detail stays in the payload itself).
        """
        return f"schedview:{job.kind}:{job.job_id}"

    @staticmethod
    def _parse_view_name(name: str) -> tuple[str, str] | None:
        parts = str(name or "").split(":", 2)
        if len(parts) == 3 and parts[0] == "schedview" \
                and parts[1] in JOB_KINDS and parts[2]:
            return parts[1], parts[2]
        return None

    def _project_row(self, row: dict[str, Any]) -> UnifiedJob:
        """One canonical row -> view job. Pure derivation: next_run,
        last_run, enabled and missed policy are canonical's values,
        never recomputed here."""
        name = str(row.get("name") or "")
        parsed = self._parse_view_name(name)
        canon_kind = str(row.get("kind") or "").lower()
        kind_map = {"cron": "cron", "daily": "cron", "rrule": "cron",
                    "every": "interval", "at": "once"}
        kind = parsed[0] if parsed else kind_map.get(canon_kind, "cron")
        job_id = parsed[1] if parsed else str(row.get("id") or name)
        spec = row.get("spec")
        if canon_kind == "every":
            text = str(spec or "").strip()
            if text.startswith("every "):
                text = text[6:].strip().rstrip("s")
            try:
                recurrence = {"type": "interval", "spec": float(text)}
            except ValueError:
                recurrence = {"type": "interval", "spec": spec}
        elif canon_kind == "at":
            recurrence = {"type": "once",
                          "spec": row.get("next_run") or spec}
        elif canon_kind == "daily":
            text = str(spec or "").split("[")[0].strip()
            hhmm = text.split()[0] if text else "00:00"
            try:
                hh, mm = hhmm.split(":")
                recurrence = {"type": "cron",
                              "spec": f"{int(mm)} {int(hh)} * * *"}
            except (ValueError, IndexError):
                recurrence = {"type": "cron", "spec": spec}
        else:  # cron / rrule / unknown: keep canonical spec verbatim
            text = str(spec or "").strip()
            for prefix in ("cron ", "rrule "):
                if text.startswith(prefix):
                    text = text[len(prefix):].strip()
            text = text.split("[")[0].strip()
            recurrence = {"type": "cron" if canon_kind != "rrule"
                          else "rrule", "spec": text}
        # Bypass __post_init__ validation: a corrupt/foreign canonical
        # row must still project (honestly, with its raw spec), not
        # crash the whole view.
        job = object.__new__(UnifiedJob)
        job.job_id = job_id
        job.name = job_id if parsed else name
        job.kind = kind
        job.recurrence = recurrence
        job.payload = {"canonical_id": row.get("id"),
                       "canonical_name": name,
                       "canonical_kind": canon_kind,
                       "payload_kind": row.get("payload_kind", ""),
                       "missed_fire_policy": str(
                           row.get("missed_fire_policy") or "fire_now"),
                       "overlap_policy": str(
                           row.get("overlap_policy") or "concurrent"),
                       "firing_claim": str(
                           row.get("firing_claim") or "")}
        job.missed_policy = view_missed_policy(
            job.payload["missed_fire_policy"])
        job.jitter_frac = 0.0  # canonical owns jitter; view adds none
        job.timezone = str(row.get("timezone") or "")
        job.enabled = bool(row.get("enabled"))
        job.next_run = row.get("next_run")
        job.last_run = row.get("last_run")
        job.run_count = int(row.get("run_count") or 0)
        job.created_at = float(row.get("created_at") or 0.0)
        job.plan = list(row.get("plan") or [])
        job.organ = str(row.get("organ") or "")
        job.allow_early = False
        job.jitter_one_shot = False
        job.priority = "scheduled"
        # Claim state is canonical's, surfaced read-only.
        job.claim_token = job.payload["firing_claim"]
        job.claimed_at = 0.0
        return job

    def _find_canonical_row(self, ref: str) -> dict[str, Any] | None:
        ref = str(ref)
        for row in self._canonical_rows():
            if ref in (str(row.get("id") or ""),
                       str(row.get("name") or "")):
                return row
            parsed = self._parse_view_name(str(row.get("name") or ""))
            if parsed and parsed[1] == ref:
                return row
        return None

    def _canonical_payload(self, job: UnifiedJob,
                           payload_kind: str | None
                           ) -> tuple[str, dict[str, Any]]:
        payload = dict(job.payload or {})
        kind = (payload_kind or payload.pop("payload_kind", None)
                or ("tool" if payload.get("tool")
                    else "message" if payload.get("text")
                    else "command" if payload.get("command")
                    else "tool"))
        if kind == "tool" and payload.get("tool"):
            return kind, {"tool": payload["tool"],
                          "args": dict(payload.get("args") or {})}
        if kind == "message" and payload.get("text"):
            return kind, {k: v for k, v in payload.items()
                          if k in ("text", "chat", "chat_key", "channel")}
        if kind == "command" and payload.get("command"):
            return kind, {k: v for k, v in payload.items()
                          if k in ("command", "env", "cwd")}
        if kind not in ("tool", "message", "command"):
            raise ValueError(
                "payload_kind must be message, tool, or command")
        # No executable payload declared: emit a named placeholder
        # tool carrying the view metadata. Firing it records an
        # honest unknown-tool failure on the canonical store rather
        # than inventing a message to the owner.
        return "tool", {"tool": "__scheduler_view_fire__",
                        "args": {"job_id": job.job_id, "kind": job.kind,
                                 "organ": job.organ, "plan": job.plan,
                                 "missed_policy": job.missed_policy,
                                 "payload": payload}}

    def _add_canonical(self, job: UnifiedJob, *,
                       payload_kind: str | None = None,
                       replace: bool = False) -> UnifiedJob:
        from .ensure import ensure_job

        name = self._view_name(job)
        existing = self._find_canonical_row(name) or \
            self._find_canonical_row(job.job_id)
        if existing is not None and not replace:
            raise ValueError(f"job_id {job.job_id!r} already exists "
                             f"on the canonical scheduler "
                             f"({existing.get('name')!r})")
        spec = recurrence_to_canonical_spec(job.recurrence)
        kind, payload = self._canonical_payload(job, payload_kind)
        policies: dict[str, Any] = {
            "missed_fire_policy": canonical_missed_policy(
                job.missed_policy),
            "timezone": job.timezone or "",
        }
        overlap = str((job.payload or {}).get("overlap_policy") or "")
        if overlap in ("concurrent", "skip", "queue"):
            policies["overlap_policy"] = overlap
        if job.jitter_frac and str(job.recurrence.get("type")) != "once":
            policies["start_jitter_s"] = (
                recurrence_period(job.recurrence, time.time(),
                                  tz=job.timezone) * job.jitter_frac)
        result = ensure_job(self._canonical, name, spec, kind, payload,
                            **policies)
        job.next_run = result.get("next_run", job.next_run)
        if result.get("enabled") is False:
            job.enabled = False
        job.payload = {**(job.payload or {}),
                       "canonical_id": result.get("id"),
                       "canonical_name": name,
                       "canonical_missed_policy":
                           policies["missed_fire_policy"],
                       "canonical_status": result.get("status")}
        self._record_learning("view_add_job", True,
                              detail=f"canonical job {name} emitted")
        return job

    def _due_verdict_canonical(self, row: dict[str, Any],
                               at: float) -> dict[str, Any]:
        """Peek verdict derived from canonical row state only.

        No claim is minted and no schedule advanced: ``action`` is
        what canonical's missed-fire policy *will* do at tick time
        (inside grace = merely late, fires; beyond grace the stored
        policy decides), ``next_run`` is canonical's stored value.
        """
        job = self._project_row(row)
        next_run = float(row.get("next_run") or at)
        lateness = at - next_run
        grace = float(getattr(self._canonical, "missed_grace_s",
                              300.0) or 0.0)
        policy = job.payload["missed_fire_policy"]
        missed = lateness > grace
        if not missed or policy == "fire_now":
            action, fire = "fire_once", [next_run]
        else:  # skip / next_only: canonical advances past it at tick
            action, fire = "skipped", []
        return {"job": job, "id": row.get("id"), "action": action,
                "fire": fire, "next_run": row.get("next_run"),
                "missed_count": 1 if missed else 0,
                "missed_count_basis": "canonical_row",
                "coalesced": 0,
                "skipped_count": 1 if action == "skipped" else 0,
                "truncated": 0, "truncated_unknown": False,
                "source": "canonical",
                "missed_fire_policy": policy,
                "lateness_s": lateness,
                "claim_token": job.claim_token,
                "claimed": bool(job.claim_token)}

    def _due_canonical(self, *, now: float | None,
                       mode: str) -> list[dict[str, Any]]:
        at = now if now is not None else time.time()
        due_rows = [r for r in self._canonical_rows()
                    if r.get("enabled") and r.get("next_run")
                    and float(r["next_run"]) <= at]
        due_rows.sort(key=lambda r: (float(r["next_run"]),
                                     str(r.get("name") or "")))
        if mode == "peek":
            return [self._due_verdict_canonical(r, at) for r in due_rows]
        # Claim = firing, and firing truth is canonical's tick:
        # atomic claim, missed-fire, overlap, blackout, retry and
        # grants are decided there, never re-decided here.
        tick = getattr(self._canonical, "tick", None)
        if not callable(tick):
            raise RuntimeError(
                "canonical scheduler has no tick() — refusing to "
                "invent a view-side claim/missed-fire regime")
        outcomes = tick() or []
        after = {str(r.get("id")): r for r in self._canonical_rows()}
        verdicts = []
        for row in due_rows:
            verdict = self._due_verdict_canonical(row, at)
            outcome = next(
                (o for o in outcomes if isinstance(o, dict) and
                 str(o.get("id") or o.get("job_id") or "") ==
                 str(row.get("id")) or
                 (isinstance(o, dict) and o.get("name") and
                  o.get("name") == row.get("name"))), None)
            current = after.get(str(row.get("id")))
            if outcome is not None:
                verdict["action"] = "fired"
                verdict["fire"] = [float(row["next_run"])]
            elif current is None or not current.get("enabled") or \
                    float(current.get("next_run") or 0) > at:
                # Canonical advanced/disabled it without executing:
                # missed-fire skip, overlap skip, or blackout.
                verdict["action"] = "skipped"
                verdict["fire"] = []
            else:
                # Still due: claim held elsewhere, dependency, or
                # pressure deferral — canonical will retry next tick.
                verdict["action"] = "deferred"
                verdict["fire"] = []
            verdict["next_run"] = (current or {}).get("next_run")
            verdict["tick_outcome"] = outcome
            verdict["job"] = self._project_row(current or row)
            verdicts.append(verdict)
        return verdicts

    # ── store (standalone timing-math mode) ──────────────────────────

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
        """Health: canonical's in projection mode; standalone store
        damage/duplicates otherwise."""
        if self._canonical is not None:
            health = getattr(self._canonical, "health", None)
            if callable(health):
                out = dict(health() or {})
                out.setdefault("ok", True)
                out.update(source="canonical", projection=True,
                           jobs=len(self._canonical_rows()))
                return out
            return {"ok": True, "reasons": [], "source": "canonical",
                    "projection": True,
                    "jobs": len(self._canonical_rows())}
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
                rng: random.Random | None = None,
                payload_kind: str | None = None,
                replace: bool = False) -> UnifiedJob:
        """Add a job.

        Projection mode: emits a canonical job (recurrence rendered
        to a canonical spec, missed policy mapped to canonical
        vocabulary, jitter handed to canonical ``start_jitter_s``)
        and returns the job with canonical ``next_run``/id stamped.
        ``replace=True`` upserts via the canonical registrar instead
        of refusing a duplicate.

        Standalone mode: computes + stores its first jittered
        ``next_run``. ``now`` is injectable for tests; ``rng`` seeds
        the first jitter draw. A one-shot already in the past is
        refused by name. When a store is attached, persistence
        failure rolls the add back and raises.
        """
        if self._canonical is not None:
            return self._add_canonical(
                job, payload_kind=payload_kind, replace=replace)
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
        if self._canonical is not None:
            row = self._find_canonical_row(job_id)
            if row is None:
                return False
            return bool(self._canonical.remove(
                row.get("id") or row.get("name")))
        removed = self._jobs.pop(job_id, None) is not None
        if removed:
            self._save_best_effort("remove_job")
        return removed

    def get_job(self, job_id: str) -> UnifiedJob | None:
        if self._canonical is not None:
            row = self._find_canonical_row(job_id)
            return self._project_row(row) if row is not None else None
        return self._jobs.get(job_id)

    def list_jobs(self) -> list[UnifiedJob]:
        if self._canonical is not None:
            return [self._project_row(r)
                    for r in self._canonical_rows()]
        return list(self._jobs.values())

    # ── the one next_run ─────────────────────────────────────────────

    def next_run(self, job_id: str, *,
                 now: float | None = None,
                 mode: str = "peek") -> float | None:
        """When ``job_id`` fires next.

        ``mode="peek"`` (default) is a pure read: the stored value,
        even when stale — views never consume a firing. In
        projection mode that is the canonical row's ``next_run``,
        verbatim. ``mode="claim"`` delegates firing to canonical
        ``tick()`` in projection mode (then re-reads the row);
        standalone, it applies the timing-math missed policy.
        """
        if mode not in ("peek", "claim"):
            raise ValueError("mode must be peek|claim")
        if self._canonical is not None:
            row = self._find_canonical_row(job_id)
            if row is None:
                raise KeyError(f"unknown job: {job_id!r}")
            if mode == "peek":
                return row.get("next_run")
            at = now if now is not None else time.time()
            if row.get("next_run") and float(row["next_run"]) > at:
                return row.get("next_run")
            self._due_canonical(now=at, mode="claim")
            current = self._find_canonical_row(job_id)
            return current.get("next_run") if current else None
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
            "next_run": (job.next_run if self._canonical is not None
                         else self.next_run(job.job_id, now=now)),
            "last_run": job.last_run,
            "run_count": job.run_count,
        }
        if self._canonical is not None:
            row["source"] = "canonical"
            row["canonical_id"] = (job.payload or {}).get("canonical_id")
            row["canonical_name"] = (job.payload or {}).get(
                "canonical_name")
            row["missed_fire_policy"] = (job.payload or {}).get(
                "missed_fire_policy")
        if job.kind == "mission":
            row["plan"] = job.plan
        if job.kind == "organ_tick":
            row["organ"] = job.organ
        return row

    def cron_view(self, *, now: float | None = None) -> list[dict[str, Any]]:
        """Cron-kind jobs (user cron + agent cron + daily), by next run."""
        rows = [self._view_row(j, now=now) for j in self.list_jobs()
                if j.kind == "cron" and j.enabled]
        return sorted(rows, key=lambda r: (r["next_run"] is None,
                                            r["next_run"] or 0.0))

    def interval_view(self, *, now: float | None = None) -> list[dict[str, Any]]:
        """Interval-kind jobs (``every N seconds``), by next run."""
        rows = [self._view_row(j, now=now) for j in self.list_jobs()
                if j.kind == "interval" and j.enabled]
        return sorted(rows, key=lambda r: (r["next_run"] is None,
                                            r["next_run"] or 0.0))

    def mission_view(self, *, now: float | None = None) -> list[dict[str, Any]]:
        """Mission jobs: scheduled work with a plan, by next run."""
        rows = [self._view_row(j, now=now) for j in self.list_jobs()
                if j.kind == "mission" and j.enabled]
        return sorted(rows, key=lambda r: (r["next_run"] is None,
                                            r["next_run"] or 0.0))

    def organ_tick_view(self, *, now: float | None = None) -> list[dict[str, Any]]:
        """Organ-tick jobs (idle / presence / heartbeat ticks), by next run."""
        rows = [self._view_row(j, now=now) for j in self.list_jobs()
                if j.kind == "organ_tick" and j.enabled]
        return sorted(rows, key=lambda r: (r["next_run"] is None,
                                            r["next_run"] or 0.0))

    # ── due / advance ────────────────────────────────────────────────

    def due_jobs(self, *, now: float | None = None,
                 mode: str = "peek",
                 claim_ttl_s: float = 300.0) -> list[dict[str, Any]]:
        """Jobs due at ``now``, oldest first (no starvation).

        Projection mode: ``peek`` derives verdicts from canonical
        row state (no token minted, nothing advanced); ``claim``
        delegates firing to canonical ``tick()`` — claim fencing
        and missed-fire decisions are canonical's alone — and
        reports each due job as fired / skipped / deferred from
        canonical state after the tick. ``claim_ttl_s`` is ignored
        there (canonical owns claim staleness).

        Standalone mode: ``peek`` computes verdicts on copies;
        ``claim`` applies the timing-math policy, advances, stamps
        a claim token and persists (the library contract the
        department self-proof exercises).
        """
        if mode not in ("peek", "claim"):
            raise ValueError("mode must be peek|claim")
        if self._canonical is not None:
            return self._due_canonical(now=now, mode=mode)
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
                entry = {"job": job, "id": job.job_id,
                         "source": "standalone", **verdict}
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
        """Record/fire a job; returns whether it fired.

        Projection mode: delegates to canonical
        ``run_now(consume=advance)`` — canonical executes, advances
        and records; the view records nothing itself. A supplied
        ``claim_token`` is checked against canonical claim state
        when the row exposes it (mismatch = stale executor, returns
        False, fires nothing); when canonical does not expose claim
        state the token cannot be verified here and canonical's own
        claim inside ``run_now`` is the fence.

        Standalone mode: records the firing, advances, persists;
        ``claim_token`` fences against the standalone store.
        """
        if self._canonical is not None:
            row = self._find_canonical_row(job_id)
            if row is None:
                raise KeyError(f"unknown job: {job_id!r}")
            exposed = str(row.get("firing_claim") or "")
            if claim_token is not None and exposed and \
                    exposed != claim_token:
                self._record_learning(
                    "view_mark_fired", False, status="denied",
                    detail=f"stale canonical claim for {job_id}")
                return False
            run_now = getattr(self._canonical, "run_now", None)
            if not callable(run_now):
                raise RuntimeError(
                    "canonical scheduler has no run_now() — refusing "
                    "to record a view-side firing")
            run_now(row.get("id") or row.get("name"),
                    consume=bool(advance))
            self._record_learning(
                "view_mark_fired", True,
                detail=f"canonical job {job_id} fired via run_now")
            return True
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


#: Back-compat alias (wave-15 rename): existing importers keep
#: working, but new code must use SchedulerView — UnifiedScheduler
#: is the autonomy loop's class name, not this view's.
UnifiedScheduler = SchedulerView

#: Back-compat / symmetric alias for the view job row.
SchedulerViewJob = UnifiedJob
