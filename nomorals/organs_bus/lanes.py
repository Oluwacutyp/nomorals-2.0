"""Parallel pub/sub lanes for the organs bus department.

The lane specialist: many topics (per-key queues) run in parallel,
each topic strictly FIFO, so one slow organ/topic can never
head-of-line block another — the exact starvation shape a single
one-by-one drain creates.  A reserved owner lane means
owner-interactive work never waits behind background topics even
when every background lane is saturated.  Aging keeps low-priority
topics from starving under a stream of high-priority work, and
backpressure is explicit and bounded (``LaneFull``) instead of an
unbounded queue silently eating memory — with the owner's override
always unlimited (``max_pending=0``).

This is a leaf specialist (stdlib only): the organs bus sits at
layer 0, imported by ``nomorals/__init__`` itself, so it imports
nothing from the rest of the system.  Profile-aware sizing and the
shared department-learning contract are injected by the composition
root (see :mod:`nomorals.organs_bus.department`); capability is
invariant across profiles, only lane width adapts.
"""

from __future__ import annotations

import math
import os
import threading
import time
from collections import deque
from concurrent.futures import Future
from typing import Any, Callable, Iterable

__all__ = ["LaneFull", "TopicLaneExecutor", "resolve_lane_workers"]


class LaneFull(RuntimeError):
    """Backpressure: the bounded pending queue is full.

    Raised instead of silently dropping or unboundedly buffering.
    The owner override is ``max_pending=0`` (unlimited) — nothing
    here ever refuses the owner by default.
    """


def resolve_lane_workers(workers: int | None = None, *,
                         items: int | None = None,
                         env_var: str = "NM_ORGANS_BUS_WORKERS",
                         sizing_hook: Callable[[], int | None] | None = None,
                         ) -> int:
    """Lane width: explicit > owner env override > injected
    profile-aware sizing hook > CPU count.  ``0``/negative from the
    owner means unlimited, sized to the work.  Capability never
    shrinks with the profile; only width adapts."""
    if workers is not None and (isinstance(workers, bool)
                                or not isinstance(workers, int)):
        raise TypeError("workers must be an integer")
    if items is not None and (isinstance(items, bool)
                              or not isinstance(items, int)):
        raise TypeError("items must be an integer")
    chosen: int | None = workers
    if chosen is None:
        raw = (os.environ.get(env_var) or "").strip()
        if raw:
            try:
                chosen = int(raw)
            except ValueError:
                chosen = None
    if chosen is None and sizing_hook is not None:
        try:
            chosen = sizing_hook()
        except Exception:  # noqa: BLE001 - sizing is advisory, fail-open
            chosen = None
    if chosen is None or chosen <= 0:
        base = max(8, (os.cpu_count() or 4) * 4)
        chosen = max(base, items or 0)
    if items is not None:
        chosen = min(chosen, max(1, items))
    return max(1, int(chosen))


class _Job:
    __slots__ = ("key", "fn", "args", "kwargs", "priority", "owner",
                 "seq", "enqueued_at", "future")

    def __init__(self, key: str, fn: Callable[..., Any], args: tuple,
                 kwargs: dict, priority: float, owner: bool,
                 seq: int) -> None:
        self.key = key
        self.fn = fn
        self.args = args
        self.kwargs = kwargs
        self.priority = float(priority)
        self.owner = bool(owner)
        self.seq = seq
        self.enqueued_at = time.monotonic()
        self.future: Future = Future()


class TopicLaneExecutor:
    """Per-topic FIFO lanes over a parallel worker pool.

    Guarantees, all proven in the department self-proof:

    * **Per-topic ordering** — jobs for one key run one at a time,
      in submission order, however long each takes.
    * **No head-of-line blocking** — a blocked/slow topic occupies
      only its own lane; other topics dispatch immediately.
    * **Owner lane** — ``owner=True`` jobs may use ``owner_reserve``
      extra workers beyond the background width, so owner work
      never waits behind saturated background topics.
    * **Aging / no starvation** — waiting heads gain effective
      priority over time, so a low-priority topic eventually wins
      a lane even under continuous high-priority arrivals.
    * **Backpressure** — ``max_pending`` bounds queued (not
      running) jobs; overflow raises :class:`LaneFull` (or blocks
      up to ``block_timeout`` when asked).  ``0`` = unlimited,
      the owner default.
    * **Metrics** — submitted/completed/failed/rejected, per-key
      depths, wait/run latency, high-water pending.
    """

    def __init__(self, workers: int | None = None, *,
                 owner_reserve: int = 1,
                 max_pending: int = 0,
                 aging_interval_s: float = 1.0,
                 aging_boost: float = 1.0,
                 sizing_hook: Callable[[], int | None] | None = None,
                 name: str = "organs-bus-lane") -> None:
        for _name, _value in (("owner_reserve", owner_reserve),
                              ("max_pending", max_pending)):
            if isinstance(_value, bool) or not isinstance(_value, int):
                raise TypeError(f"{_name} must be an integer")
        for _name, _value in (("aging_interval_s", aging_interval_s),
                              ("aging_boost", aging_boost)):
            if isinstance(_value, bool) or not isinstance(
                    _value, (int, float)) or not math.isfinite(
                    float(_value)):
                raise TypeError(f"{_name} must be a finite number")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("name must be a non-blank string")
        self.workers = resolve_lane_workers(workers,
                                            sizing_hook=sizing_hook)
        self.owner_reserve = max(0, int(owner_reserve))
        self.max_pending = max(0, int(max_pending))
        self.aging_interval_s = max(0.001, float(aging_interval_s))
        # Negative aging would actively starve waiting topics.
        self.aging_boost = max(0.0, float(aging_boost))
        self._name = name
        self._cond = threading.Condition()
        self._queues: dict[str, deque[_Job]] = {}
        self._running_keys: set[str] = set()
        self._running = 0
        self._running_background = 0
        self._pending = 0
        self._seq = 0
        self._shutdown = False
        self._metrics: dict[str, Any] = {
            "submitted": 0, "completed": 0, "failed": 0,
            "cancelled": 0,
            "rejected_backpressure": 0, "owner_submitted": 0,
            "pending_high_water": 0, "wait_ms_total": 0.0,
            "run_ms_total": 0.0, "run_ms_max": 0.0,
        }
        # Lazy thread spawn: a wide lane (owner-unlimited sizing)
        # must not eagerly create hundreds of threads for a handful
        # of events. Threads grow on demand up to workers+reserve;
        # capability/width is unchanged, only idle cost drops.
        self._total_threads = self.workers + self.owner_reserve
        self._threads: list[threading.Thread] = []

    def _ensure_threads_locked(self, needed: int) -> None:
        target = min(self._total_threads, max(1, needed))
        while len(self._threads) < target:
            thread = threading.Thread(
                target=self._worker, daemon=True,
                name=f"{self._name}-{len(self._threads)}")
            self._threads.append(thread)
            thread.start()

    # -- submission ---------------------------------------------------
    def submit(self, key: str, fn: Callable[..., Any], *args: Any,
               priority: float = 0.0, owner: bool = False,
               block_timeout: float | None = None,
               **kwargs: Any) -> Future:
        """Queue ``fn(*args, **kwargs)`` on topic ``key``'s lane."""
        if not callable(fn):
            raise TypeError("fn must be callable")
        if not isinstance(key, str) or not key.strip():
            raise ValueError("key must be a non-blank string")
        if not isinstance(owner, bool):
            raise TypeError("owner must be a boolean")
        if isinstance(priority, bool) or not isinstance(
                priority, (int, float)):
            raise TypeError("priority must be a finite number")
        if block_timeout is not None and (
                isinstance(block_timeout, bool)
                or not isinstance(block_timeout, (int, float))
                or not math.isfinite(float(block_timeout))):
            raise TypeError("block_timeout must be a finite number")
        if not math.isfinite(float(priority)):
            # NaN/inf priority breaks rank comparisons and can
            # starve every other topic silently.
            raise ValueError("priority must be finite")
        deadline = (None if block_timeout is None
                    else time.monotonic() + max(0.0, block_timeout))
        with self._cond:
            while True:
                if self._shutdown:
                    raise RuntimeError("TopicLaneExecutor is shut down")
                if (self.max_pending == 0 or owner
                        or self._pending < self.max_pending):
                    break
                if deadline is None:
                    self._metrics["rejected_backpressure"] += 1
                    raise LaneFull(
                        f"organs bus lanes full: {self._pending} pending "
                        f">= max_pending={self.max_pending} "
                        "(owner override: max_pending=0 is unlimited)")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    self._metrics["rejected_backpressure"] += 1
                    raise LaneFull(
                        "organs bus lanes full after blocking "
                        f"{block_timeout}s (backpressure)")
                self._cond.wait(timeout=remaining)
            self._seq += 1
            job = _Job(str(key), fn, args, kwargs, priority, owner,
                       self._seq)
            self._queues.setdefault(job.key, deque()).append(job)
            self._pending += 1
            self._metrics["submitted"] += 1
            if owner:
                self._metrics["owner_submitted"] += 1
            self._metrics["pending_high_water"] = max(
                self._metrics["pending_high_water"], self._pending)
            self._ensure_threads_locked(
                self._running + self._pending)
            self._cond.notify_all()
            # A cancelled queued job leaves its lane immediately
            # instead of occupying pending depth until picked.
            job.future.add_done_callback(
                lambda _fut, _job=job: self._sweep_cancelled(_job))
            return job.future

    def _sweep_cancelled(self, job: _Job) -> None:
        if not job.future.cancelled():
            return
        with self._cond:
            queue = self._queues.get(job.key)
            if queue is not None and job in queue:
                queue.remove(job)
                if not queue:
                    del self._queues[job.key]
                self._pending -= 1
                self._metrics["cancelled"] += 1
                self._cond.notify_all()

    def map_keyed(self, items: Iterable[Any],
                  key_fn: Callable[[Any], str],
                  fn: Callable[[Any], Any], *,
                  priority_fn: Callable[[Any], float] | None = None,
                  owner_fn: Callable[[Any], bool] | None = None,
                  ) -> list[Any]:
        """Run ``fn`` over ``items`` on per-key lanes; results in
        input order.  The first failure in input order raises."""
        if isinstance(items, (str, bytes, dict)) or items is None:
            raise TypeError("items must be a list")
        if not callable(key_fn) or not callable(fn):
            raise TypeError("key_fn and fn must be callable")
        seq = list(items)
        futures = [
            self.submit(key_fn(item), fn, item,
                        priority=(priority_fn(item)
                                  if priority_fn else 0.0),
                        owner=bool(owner_fn(item)) if owner_fn else False)
            for item in seq
        ]
        return [fut.result() for fut in futures]

    # -- scheduling -----------------------------------------------------
    def _effective_priority(self, job: _Job, now: float) -> float:
        waited = max(0.0, now - job.enqueued_at)
        aging = (waited / self.aging_interval_s) * self.aging_boost
        return job.priority + aging + (1000.0 if job.owner else 0.0)

    def _pick_locked(self) -> _Job | None:
        """Best eligible head job, or None.  A head is eligible when
        its key is not already running (per-topic FIFO) and a lane
        slot exists: background jobs need ``workers`` capacity,
        owner jobs may also use the reserve."""
        now = time.monotonic()
        best: _Job | None = None
        best_rank: tuple | None = None
        for key, queue in self._queues.items():
            if not queue or key in self._running_keys:
                continue
            job = queue[0]
            if job.owner:
                if self._running >= self.workers + self.owner_reserve:
                    continue
            elif self._running_background >= self.workers:
                continue
            rank = (self._effective_priority(job, now), -job.seq)
            if best_rank is None or rank > best_rank:
                best, best_rank = job, rank
        if best is None:
            return None
        queue = self._queues[best.key]
        queue.popleft()
        if not queue:
            del self._queues[best.key]
        self._pending -= 1
        self._running += 1
        if not best.owner:
            self._running_background += 1
        self._running_keys.add(best.key)
        self._metrics["wait_ms_total"] += (
            now - best.enqueued_at) * 1000.0
        return best

    def _worker(self) -> None:
        while True:
            with self._cond:
                job = None
                while job is None:
                    if self._shutdown and self._pending == 0:
                        return
                    job = self._pick_locked()
                    if job is None:
                        # Wake periodically so aging can promote a
                        # waiting head even without new arrivals.
                        self._cond.wait(timeout=0.05)
                self._cond.notify_all()  # a pending slot freed
            started = time.monotonic()
            failed = False
            cancelled = False
            result: Any = None
            error: BaseException | None = None
            if not job.future.set_running_or_notify_cancel():
                cancelled = True  # caller cancelled: not a handler failure
            else:
                try:
                    result = job.fn(*job.args, **job.kwargs)
                except BaseException as exc:  # noqa: BLE001 - reported
                    failed = True
                    error = exc
            run_ms = (time.monotonic() - started) * 1000.0
            with self._cond:
                self._running -= 1
                if not job.owner:
                    self._running_background -= 1
                self._running_keys.discard(job.key)
                self._metrics["cancelled" if cancelled else
                              "failed" if failed else "completed"] += 1
                self._metrics["run_ms_total"] += run_ms
                self._metrics["run_ms_max"] = max(
                    self._metrics["run_ms_max"], run_ms)
                self._cond.notify_all()
            # Complete the future only after metrics/running state
            # are updated: a waiter that wakes on the future must
            # never observe stale lane metrics (completed count
            # lagging the result it just received).
            if not cancelled:
                if failed and error is not None:
                    job.future.set_exception(error)
                else:
                    job.future.set_result(result)

    # -- observability / lifecycle --------------------------------------
    def stats(self) -> dict[str, Any]:
        """Metrics + live lane depths (observability surface)."""
        with self._cond:
            metrics = dict(self._metrics)
            depths = {k: len(q) for k, q in self._queues.items() if q}
            running_keys = sorted(self._running_keys)
            pending, running = self._pending, self._running
        done = metrics["completed"] + metrics["failed"]
        metrics["wait_ms_mean"] = round(
            metrics["wait_ms_total"] / done, 3) if done else 0.0
        metrics["run_ms_mean"] = round(
            metrics["run_ms_total"] / done, 3) if done else 0.0
        for key in ("wait_ms_total", "run_ms_total", "run_ms_max"):
            metrics[key] = round(metrics[key], 3)
        return {
            "workers": self.workers,
            "owner_reserve": self.owner_reserve,
            "max_pending": self.max_pending,
            "unlimited": self.max_pending == 0,
            "pending": pending, "running": running,
            "running_topics": running_keys,
            "topic_depths": depths,
            "topics": len(depths) + len(running_keys),
            "metrics": metrics,
        }

    def shutdown(self, wait: bool = True) -> None:
        if not isinstance(wait, bool):
            raise TypeError("wait must be a boolean")
        """Stop accepting work; optionally drain queued jobs first.
        Recovery posture: queued jobs are never silently dropped
        when ``wait`` is true."""
        with self._cond:
            self._shutdown = True
            self._cond.notify_all()
        if wait:
            current = threading.current_thread()
            for thread in list(self._threads):
                if thread is not current:  # self-join would deadlock
                    thread.join()

    def __enter__(self) -> "TopicLaneExecutor":
        return self

    def __exit__(self, *exc: object) -> None:
        self.shutdown()
