"""Background job execution with heartbeats — the replacement for blunt timeouts.

A tool step runs as a :class:`Job` on a daemon worker thread. A second
daemon thread — the heartbeat — emits ``tool.heartbeat`` bus events while
the worker is alive, so "slow but alive" is distinguishable from dead.
The caller never blocks on a slow job: it parks the job handle, moves on
to other work, and collects the result when it completes (or on a later
poll).

The ONLY timer left is the dead-man's switch: a job whose heartbeat goes
silent for ``MAX_MISSED_HEARTBEATS`` intervals is presumed dead — an
honest ``outcome_unknown`` ("no heartbeat for Xs; may still be running;
check state before retrying"), never a fake failure. A late result is
still collected and recorded, never presented as a fresh success.

Threads cannot be killed, so a presumed-dead job's worker may still be
running; that is reported honestly instead of hidden.
"""

from __future__ import annotations

import contextvars
import logging
import math
import threading
import time
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Callable

from .limits import clip_display, env_float, env_limit

_log = logging.getLogger(__name__)

#: How often a running job's heartbeat thread reports liveness.
HEARTBEAT_INTERVAL_S = 10.0
#: Missed heartbeat intervals before a silent job is presumed dead.
#: 5 × 10s = ~50s of silence — generous on purpose; this is a
#: lost-visibility backstop, not a performance knob.
#: NM_CORE_JOBS_MAX_MISSED_HEARTBEATS overrides at evaluation time;
#: 0 = silence never presumes a job dead.
MAX_MISSED_HEARTBEATS = 5
#: Terminal jobs older than this are swept from the registry.
#: NM_CORE_JOBS_TERMINAL_TTL_S overrides at sweep time; 0 = never
#: sweep (terminal jobs stay visible).
TERMINAL_JOB_TTL_S = 1800.0


def max_missed_heartbeats() -> int:
    return env_limit("NM_CORE_JOBS_MAX_MISSED_HEARTBEATS",
                     MAX_MISSED_HEARTBEATS)


def terminal_job_ttl_s() -> float:
    return env_float("NM_CORE_JOBS_TERMINAL_TTL_S", TERMINAL_JOB_TTL_S)

TERMINAL_STATUSES = frozenset({"done", "failed", "presumed-dead"})

#: The job currently executing on this thread (set by the worker
#: wrapper). Tools call :func:`report_progress` to attach a note.
_current_job: ContextVar["Job" | None] = ContextVar(
    "nomorals_current_job", default=None)


def report_progress(note: str) -> None:
    """Attach a progress note to the currently running job (if any).

    Tools call this voluntarily; a progress report also counts as a
    heartbeat. Never raises — a tool without a job context is unaffected.
    """
    job = _current_job.get()
    if job is None:
        return
    try:
        with job.lock:
            job.last_progress = clip_display(str(note), 300)
            job.last_heartbeat_at = time.time()
    except Exception:  # noqa: BLE001 - progress is best-effort
        pass


def current_job() -> "Job" | None:
    """The job running on this thread, or None."""
    return _current_job.get()


def job_hooks() -> tuple[Callable[[str], None], Callable[[], bool]]:
    """``(report, cancelled)`` bound to the running job, if any.

    The slice-36 chat handlers each wired these by hand; this is the
    one shared form (slice 37). ``report`` is :func:`report_progress`
    — a no-op without a job, so the synchronous path is untouched.
    ``cancelled`` is True only while a live job has had its stop
    requested; outside a job it is always False, so a pipeline that
    honours it never stops a CLI run.
    """
    job = _current_job.get()
    return report_progress, lambda: bool(
        job is not None and job.cancel_requested)


def job_cancelled() -> bool:
    """True when the running job (if any) was asked to stop."""
    return job_hooks()[1]()


@dataclass
class Job:
    """One background tool execution."""

    id: str
    tool: str
    args: dict[str, Any] = field(default_factory=dict)
    labels: dict[str, str] = field(default_factory=dict)
    status: str = "pending"  # pending|running|done|failed|presumed-dead
    started_at: float = field(default_factory=time.time)
    ended_at: float | None = None
    result: Any = None
    error: str = ""
    outcome_unknown: bool = False
    last_heartbeat_at: float = field(default_factory=time.time)
    heartbeat_count: int = 0
    last_progress: str = ""
    #: True when the worker finished AFTER the job was presumed dead.
    late_result: bool = False
    collected: bool = False
    #: Cooperative cancellation: set by :meth:`JobRegistry.cancel`.
    #: Threads cannot be killed, so workers poll this flag at their
    #: progress points and stop themselves; a job that never checks
    #: the flag is reported as still running, never as cancelled.
    cancel_requested: bool = False
    #: Heartbeat cadence for this job; the dead-man's switch fires after
    #: ``heartbeat_interval_s * max_missed_heartbeats()`` of silence.
    heartbeat_interval_s: float = HEARTBEAT_INTERVAL_S
    #: Absolute bound (seconds) on a live job, opt-in per submit. A
    #: worker blocked inside one call keeps heartbeating (its thread
    #: is alive) so heartbeat silence never fires for it — the
    #: lyric-video render ran 8+ hours this way. Past this bound the
    #: dead-man's switch presumes the job dead even WITH heartbeats;
    #: the worker, if it ever finishes, records a late result (never
    #: overwrites the verdict). None = no bound (today's behaviour).
    max_elapsed_s: float | None = None
    lock: threading.RLock = field(default_factory=threading.RLock,
                                  repr=False, compare=False)

    def done(self) -> bool:
        """True when the job reached a terminal status."""
        with self.lock:
            return self.status in TERMINAL_STATUSES

    @property
    def elapsed(self) -> float:
        end = self.ended_at if self.ended_at else time.time()
        return max(0.0, end - self.started_at)

    def snapshot(self) -> dict[str, Any]:
        """Visible state for debugging — nothing about a job is hidden."""
        with self.lock:
            return {
                "id": self.id,
                "tool": self.tool,
                "status": self.status,
                "started_at": self.started_at,
                "ended_at": self.ended_at,
                "elapsed_s": round(self.elapsed, 3),
                "error": self.error,
                "outcome_unknown": self.outcome_unknown,
                "last_heartbeat_at": self.last_heartbeat_at,
                "heartbeat_count": self.heartbeat_count,
                "heartbeat_interval_s": self.heartbeat_interval_s,
                "max_elapsed_s": self.max_elapsed_s,
                "last_progress": self.last_progress,
                "late_result": self.late_result,
                "collected": self.collected,
                "cancel_requested": self.cancel_requested,
                "labels": dict(self.labels),
            }


def _publish(topic: str, data: dict[str, Any]) -> None:
    """Best-effort bus publish — a broken bus never breaks job execution."""
    try:
        from .events import Event, global_bus

        global_bus.publish(Event(topic=topic, data=data,
                                 source="nomorals.core.jobs"))
    except Exception:  # noqa: BLE001 - events never break jobs
        _log.debug("job bus publish failed", exc_info=True)


def _exc_label(exc: BaseException) -> str:
    """Error label for a failed job: ``Type: message`` — or the bare
    type name when the exception carries no message. A dangling
    ``"Type: "`` is the empty-error shape the render layer forbids
    (a message-less failure must surface as its type, never as
    punctuation); the pre-jobs synchronous executor rendered it via
    ``describe_exc`` and the move to background jobs must not lose
    that."""
    msg = str(exc)
    return f"{type(exc).__name__}: {msg}" if msg else type(exc).__name__


class JobRegistry:
    """In-memory registry of background jobs. Thread-safe."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._jobs: dict[str, Job] = {}
        # job_id -> (worker thread, heartbeat thread, stop event)
        self._threads: dict[str, tuple[threading.Thread,
                                       threading.Thread,
                                       threading.Event]] = {}

    # ── submission ────────────────────────────────────────────────

    def submit(self, fn: Callable[[], Any], *, tool: str = "",
               args: dict[str, Any] | None = None,
               labels: dict[str, str] | None = None,
               heartbeat_interval_s: float = HEARTBEAT_INTERVAL_S,
               max_elapsed_s: float | None = None) -> Job:
        """Start ``fn`` as a background job. Returns immediately."""
        from .ids import new_short_id

        job = Job(id=new_short_id("job"), tool=tool,
                  args=dict(args or {}), labels=dict(labels or {}),
                  status="running",
                  max_elapsed_s=max_elapsed_s)
        interval = max(1.0, float(heartbeat_interval_s))
        job.heartbeat_interval_s = interval
        stop = threading.Event()
        submit_ctx = contextvars.copy_context()

        def _run_with_job() -> Any:
            # Set inside the copied context so report_progress() sees it.
            token = _current_job.set(job)
            try:
                return fn()
            finally:
                _current_job.reset(token)

        def _worker() -> None:
            try:
                outcome: tuple[str, Any] = (
                    "ok", submit_ctx.run(_run_with_job))
            except BaseException as exc:  # noqa: BLE001 - failure is data
                # BaseException too: a SystemExit/KeyboardInterrupt in
                # the worker must still settle the job, not strand it
                # "running" forever.
                outcome = ("err", exc)
            with job.lock:
                kind, val = outcome
                if job.status == "presumed-dead":
                    # Late finish after the dead-man's switch fired: record
                    # the result honestly, never overwrite the verdict or
                    # present it as a fresh success.
                    job.late_result = True
                    if kind == "ok":
                        job.result = val
                    else:
                        job.error = (f"late {_exc_label(val)}")[:500]
                elif job.status == "running":
                    if kind == "ok":
                        job.status = "done"
                        job.result = val
                    else:
                        job.status = "failed"
                        job.error = _exc_label(val)[:500]
                job.ended_at = time.time()
            stop.set()
            _publish("tool.job", {"job_id": job.id, "tool": job.tool,
                                  "phase": job.status,
                                  "late_result": job.late_result,
                                  "elapsed_s": round(job.elapsed, 3)})

        def _heartbeat(worker: threading.Thread) -> None:
            while not stop.wait(interval):
                if not worker.is_alive():
                    break
                with job.lock:
                    if job.status != "running":
                        break
                    job.last_heartbeat_at = time.time()
                    job.heartbeat_count += 1
                    progress = job.last_progress
                    count = job.heartbeat_count
                _publish("tool.heartbeat", {
                    "job_id": job.id, "tool": job.tool, "alive": True,
                    "progress": progress, "heartbeat": count,
                    "elapsed_s": round(time.time() - job.started_at, 1),
                })

        worker = threading.Thread(target=_worker,
                                  name=f"job-{job.id}", daemon=True)
        hb = threading.Thread(target=_heartbeat, args=(worker,),
                              name=f"job-{job.id}-hb", daemon=True)
        with self._lock:
            self._jobs[job.id] = job
            self._threads[job.id] = (worker, hb, stop)
        try:
            worker.start()
            hb.start()
        except Exception as exc:  # noqa: BLE001 - settle, never strand
            stop.set()
            with job.lock:
                if job.status == "running":
                    job.status = "failed"
                    job.error = f"worker thread failed to start: {exc}"[:500]
                    job.ended_at = time.time()
            raise
        _publish("tool.job", {"job_id": job.id, "tool": job.tool,
                              "phase": "submitted"})
        return job

    def cancel(self, job_id: str) -> bool:
        """Request cooperative cancellation of a live job.

        Sets ``cancel_requested`` on the job; workers that poll the
        flag at progress points (the download backends do, via
        :func:`current_job`) stop themselves and finish as failed
        with a cancellation error.  Returns False for unknown or
        already-terminal jobs — a finished job cannot be cancelled
        and this never pretends otherwise.
        """
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            return False
        with job.lock:
            if job.status in TERMINAL_STATUSES:
                return False
            job.cancel_requested = True
        _publish("tool.job", {"job_id": job.id, "tool": job.tool,
                              "phase": "cancel-requested"})
        return True

    # ── dead-man's switch ─────────────────────────────────────────

    def _evaluate(self, job: Job, now: float) -> None:
        """Presume a silent running job dead. Honest UNKNOWN, never failure.

        Silence means the heartbeat stopped arriving — lost visibility
        into the job — not "the tool is slow". A slow job that keeps
        heartbeating runs as long as it needs — UNLESS the job carries
        ``max_elapsed_s``: a worker blocked inside one call keeps its
        thread alive, so it heartbeats forever while doing nothing
        (the lyric-video render ran 8+ hours this way). Past the
        absolute bound the job is presumed dead even with heartbeats.
        """
        with job.lock:
            if job.status != "running":
                return
            silent = now - job.last_heartbeat_at
            missed = max_missed_heartbeats()
            # missed=0 → silence alone never presumes death; only an
            # explicit max_elapsed_s bound can still fire.
            limit = (job.heartbeat_interval_s * missed
                     if missed > 0 else float("inf"))
            if silent < limit:
                if job.max_elapsed_s is None:
                    return
                if now - job.started_at < job.max_elapsed_s:
                    return
                job.status = "presumed-dead"
                job.outcome_unknown = True
                job.error = (
                    f"ran past its {job.max_elapsed_s:.0f}s bound "
                    f"({now - job.started_at:.0f}s elapsed) with the "
                    f"worker still alive — outcome UNKNOWN "
                    f"(outcome_unknown): the job may still be running; "
                    f"check state before retrying, never re-issue blindly")
                _log.warning(
                    "job %s (%s) presumed dead after %.0fs past its bound",
                    job.id, job.tool, now - job.started_at)
                _publish("tool.job", {"job_id": job.id, "tool": job.tool,
                                      "phase": "presumed-dead",
                                      "silent_s": round(silent, 1)})
                return
            job.status = "presumed-dead"
            job.outcome_unknown = True
            job.error = (
                f"no heartbeat for {silent:.0f}s "
                f"({missed} missed intervals) — outcome "
                f"UNKNOWN (outcome_unknown): the job may still be running; "
                f"check state before retrying, never re-issue blindly")
        _log.warning("job %s (%s) presumed dead after %.0fs without heartbeat",
                     job.id, job.tool, silent)
        _publish("tool.job", {"job_id": job.id, "tool": job.tool,
                              "phase": "presumed-dead",
                              "silent_s": round(silent, 1)})

    def reap(self) -> int:
        """Evaluate the dead-man's switch on all running jobs."""
        now = time.time()
        flagged = 0
        with self._lock:
            jobs = list(self._jobs.values())
        for job in jobs:
            before = job.status
            self._evaluate(job, now)
            if job.status != before:
                flagged += 1
        return flagged

    # ── collection ────────────────────────────────────────────────

    def poll(self, job_id: str) -> Job | None:
        """Current state of one job (evaluates the dead-man's switch)."""
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            return None
        self._evaluate(job, time.time())
        return job

    def collect(self, job_id: str,
                timeout: float | None = None) -> Job | None:
        """Wait for one job up to ``timeout`` seconds (None = forever).

        Returns the job in whatever state it is in when the wait ends —
        callers check ``job.done()`` / ``job.status``. Never raises for a
        missing job (returns None).
        """
        job = self.poll(job_id)
        if job is None or job.done():
            return job
        with self._lock:
            threads = self._threads.get(job_id)
        worker = threads[0] if threads else None
        if worker is not None:
            worker.join(timeout if timeout is None else max(0.0, timeout))
        job = self.poll(job_id)
        return job

    def collect_ready(self, labels: dict[str, str] | None = None
                      ) -> list[Job]:
        """Non-blocking harvest of uncollected terminal jobs.

        ``labels`` filters (e.g. ``{"owner": "devon"}``). Harvested jobs
        are marked collected so a later poll never returns them twice.
        """
        self.reap()
        out: list[Job] = []
        with self._lock:
            jobs = list(self._jobs.values())
        for job in jobs:
            with job.lock:
                if not job.done() or job.collected:
                    continue
                if labels and any(job.labels.get(k) != v
                                 for k, v in labels.items()):
                    continue
                job.collected = True
            out.append(job)
        return out

    # ── visibility ────────────────────────────────────────────────

    def list(self, status: str | None = None,
             labels: dict[str, str] | None = None) -> list[dict[str, Any]]:
        """Every job's visible state — nothing disappears silently."""
        self.reap()
        with self._lock:
            jobs = list(self._jobs.values())
        out = []
        for job in jobs:
            snap = job.snapshot()
            if status and snap["status"] != status:
                continue
            if labels and any(snap["labels"].get(k) != v
                             for k, v in labels.items()):
                continue
            out.append(snap)
        return out

    def expire_terminal(
            self, *, ttl_s: float,
            predicate: Callable[[dict[str, Any]], bool] | None = None,
            now: float | None = None) -> list[dict[str, Any]]:
        """Drop terminal jobs older than ``ttl_s`` matching
        ``predicate(snapshot)``; return their snapshots.

        Returned snapshots are stripped to metadata (no
        result/args/error/progress/labels), so a caller can
        surface *that* a job expired without leaking its
        payload to the wrong audience. Running jobs never
        expire here, and neither do presumed-dead jobs
        whose worker has not finished (``ended_at`` unset):
        their late result must land somewhere pollable, so
        they stay listed (named) until the worker settles
        and the TTL runs from ``ended_at``. Non-finite or
        ``ttl_s <= 0`` expires nothing. Exactly-once:
        dropped jobs leave the registry, so a second call
        cannot re-report them.
        """
        if not math.isfinite(ttl_s) or ttl_s <= 0:
            return []
        self.reap()
        at = time.time() if now is None else float(now)
        out: list[dict[str, Any]] = []
        with self._lock:
            items = list(self._jobs.items())
        for job_id, job in items:
            with job.lock:
                terminal = job.status in TERMINAL_STATUSES
                ended = job.ended_at
                age = at - ended if ended else -1.0
                snap = job.snapshot() if terminal else None
            if (not terminal or ended is None
                    or age <= ttl_s or snap is None):
                continue
            if predicate is not None and not predicate(snap):
                continue
            with job.lock:
                # A late finish / collection between snapshot
                # and delete must not be silently destroyed.
                if (job.status != snap["status"]
                        or job.ended_at != ended
                        or job.late_result != snap["late_result"]
                        or job.collected != snap["collected"]):
                    continue
            with self._lock:
                # Re-check identity: a same-id replacement
                # must never be dropped for the old job.
                if self._jobs.get(job_id) is not job:
                    continue
                del self._jobs[job_id]
                self._threads.pop(job_id, None)
            for _k in ("error", "last_progress", "labels",
                       "args", "result"):
                snap.pop(_k, None)
            snap["age_s"] = round(age, 3)
            out.append(snap)
        return out

    def sweep(self) -> int:
        """Drop terminal jobs older than the terminal TTL
        (``terminal_job_ttl_s()``; 0 = never sweep). Returns count."""
        ttl = terminal_job_ttl_s()
        if ttl <= 0:
            return 0
        now = time.time()
        dropped = 0
        with self._lock:
            for job_id, job in list(self._jobs.items()):
                with job.lock:
                    terminal = job.status in TERMINAL_STATUSES
                    age = now - (job.ended_at or job.started_at)
                if terminal and age > ttl:
                    del self._jobs[job_id]
                    self._threads.pop(job_id, None)
                    dropped += 1
        return dropped


_registry: JobRegistry | None = None
_registry_lock = threading.Lock()


def shared_registry() -> JobRegistry:
    """Process-wide job registry — one visible place for all parked jobs."""
    global _registry
    with _registry_lock:
        if _registry is None:
            _registry = JobRegistry()
        return _registry
