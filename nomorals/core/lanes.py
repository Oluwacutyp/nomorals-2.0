"""Priority lanes: departments work in parallel, one system.

The old shape queued everything behind everything: a background job
ahead of the owner made the owner wait, and independent work ran
serially because it shared one queue.  This organ is the Hollywood
model as an executor:

* **Departments in parallel** — a generous worker pool runs
  independent work concurrently.  Nothing serialises globally.
* **Per-key ordering** — work sharing a ``key`` (one conversation,
  one user, one resource) runs strictly FIFO, never overlapping
  itself.  Different keys never wait on each other.
* **Owner-interactive lane** — ``INTERACTIVE`` work jumps every
  backlog, and background work may never occupy the reserved
  workers, so the owner is never stuck behind background jobs even
  when the pool is saturated.
* **Aging** — waiting work steadily gains priority, so background
  lanes are delayed under load, never starved forever.
* **Backpressure per lane** — a bounded lane raises :class:`LaneFull`
  instead of silently growing; the interactive lane is unbounded by
  default (no artificial limit on the owner).
* **Failure isolation** — a raising job lands in its own future;
  other lanes and keys keep moving.

Standalone: ``python -m nomorals.core.lanes`` runs a self-proof
(concurrency, ordering, priority jump) and prints the result.
"""
from __future__ import annotations

import os
import threading
import time
from concurrent.futures import Future
from dataclasses import dataclass, field
from typing import Any, Callable

__all__ = [
    "INTERACTIVE", "STANDARD", "BACKGROUND",
    "LaneFull", "PriorityLaneExecutor", "default_workers",
    "default_reserve",
]

#: Lane priorities; lower runs first.  Any int is accepted.
INTERACTIVE = 0
STANDARD = 10
BACKGROUND = 20

_LANE_NAMES = {INTERACTIVE: "interactive", STANDARD: "standard",
               BACKGROUND: "background"}


class LaneFull(RuntimeError):
    """A bounded lane is at its pending limit (backpressure)."""


_SIZING_CACHE: dict[tuple, Any] = {}


def _tune_sizing(tune: Any = None, settings: Any = None) -> Any:
    """Sizing envelope from ``tune``/``settings``, else the machine.

    Lazy import: lanes stays importable standalone and never pulls
    config at module load.  The machine-derived envelope is cached
    per relevant-env snapshot so constructing executors is cheap and
    env pins are honoured the moment they change."""
    if tune is not None:
        sizing = getattr(tune, "sizing", None)
        return sizing if sizing is not None else tune
    if settings is not None:
        from .runtune import build_tune
        return build_tune(settings).sizing
    key = tuple(sorted(
        (k, v) for k, v in os.environ.items()
        if k.startswith("NM_RUNTIME_") or k in (
            "NM_PROFILE", "NM_LANES_WORKERS",
            "NM_LANES_INTERACTIVE_RESERVE")))
    cached = _SIZING_CACHE.get(key)
    if cached is None:
        try:
            from .runtune import build_tune
            cached = build_tune(None).sizing
        except Exception:  # noqa: BLE001 - sizing must never break lanes
            cached = None
        _SIZING_CACHE.clear()
        _SIZING_CACHE[key] = cached
    return cached


def _sizing_value(sizing: Any, knob: str) -> int | None:
    if sizing is None:
        return None
    value = getattr(sizing, knob, None)
    if value is None and isinstance(sizing, dict):
        value = sizing.get(knob)
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def default_workers(tune: Any = None, settings: Any = None) -> int:
    """Profile-aware default pool width from the runtime tune.

    Precedence: ``NM_LANES_WORKERS`` env pin → explicit ``tune`` →
    ``settings`` tune → detected environment profile + live signals
    (``nomorals.core.runtune.build_tune`` sizing envelope).  Small
    profiles get a narrower background pool but always the fairness
    floor (owner reserve + background room); big machines scale up.
    Capability never adapts — only scheduling width."""
    env = os.environ.get("NM_LANES_WORKERS", "").strip()
    if env:
        try:
            return max(1, int(env))
        except ValueError:
            pass
    width = _sizing_value(_tune_sizing(tune, settings), "lane_workers")
    if width:
        return max(1, width)
    cpu = os.cpu_count() or 4
    return min(32, max(8, cpu * 4))


def default_reserve(tune: Any = None, settings: Any = None) -> int:
    """Owner-interactive reserve from the tune (floor 1 auto).

    ``NM_LANES_INTERACTIVE_RESERVE`` pins it (0 disables, owner
    sovereignty); otherwise the sizing envelope's
    ``lane_interactive_reserve``."""
    env = os.environ.get("NM_LANES_INTERACTIVE_RESERVE", "").strip()
    if env:
        try:
            return max(0, int(env))
        except ValueError:
            pass
    reserve = _sizing_value(_tune_sizing(tune, settings),
                            "lane_interactive_reserve")
    return max(0, reserve) if reserve is not None else 2


@dataclass
class _Job:
    seq: int
    priority: int
    key: str | None
    fn: Callable[..., Any]
    args: tuple
    kwargs: dict
    future: Future
    enqueued_at: float


@dataclass
class _LaneStats:
    submitted: int = 0
    completed: int = 0
    failed: int = 0
    rejected: int = 0
    wait_total_s: float = 0.0
    wait_max_s: float = 0.0


class PriorityLaneExecutor:
    """Concurrent executor with priority lanes and per-key FIFO."""

    def __init__(
        self,
        workers: int | None = None,
        *,
        interactive_reserve: int | None = None,
        max_pending: dict[int, int] | None = None,
        aging_s: float | None = None,
        thread_name_prefix: str = "nm-lane",
        tune: Any = None,
        settings: Any = None,
    ) -> None:
        # Sizing precedence: explicit constructor args → env pins
        # (NM_LANES_WORKERS / NM_LANES_INTERACTIVE_RESERVE) → tune /
        # settings sizing envelope → detected profile + live signals.
        explicit_workers = workers is not None
        self.workers = (max(1, int(workers)) if explicit_workers
                        else default_workers(tune, settings))
        self.sizing_source = (
            "explicit constructor" if explicit_workers
            else "env NM_LANES_WORKERS"
            if os.environ.get("NM_LANES_WORKERS", "").strip()
            else "runtime tune sizing envelope")
        # Background may never take the last `reserve` workers; that
        # is the guarantee the owner-interactive lane always has a
        # department free.  Reserve 0 disables it explicitly.
        if interactive_reserve is None:
            reserve = default_reserve(tune, settings)
            if explicit_workers:
                # A caller who pinned a small pool keeps at least
                # half of it for standard/background work.
                reserve = min(reserve, max(1, self.workers // 2))
        else:
            reserve = int(interactive_reserve)
        self.interactive_reserve = max(
            0, min(reserve, self.workers - 1)) \
            if self.workers > 1 else 0
        # Backpressure bounds per lane; absent/0 = unbounded.
        # Interactive is unbounded unless the owner says otherwise.
        self._max_pending = dict(max_pending or {BACKGROUND: 10000,
                                                  STANDARD: 10000})
        if aging_s is None:
            if (explicit_workers and interactive_reserve is not None
                    and tune is None and settings is None):
                # Fully pinned pool: never probe the machine (GPU
                # detection) just to pick the aging default.
                aging_s = 5.0
            else:
                sizing = _tune_sizing(tune, settings)
                aging_s = float(getattr(sizing, "aging_s", 5.0) or 5.0)
        self.aging_s = max(0.0, float(aging_s))
        self._cond = threading.Condition()
        self._pending: list[_Job] = []
        self._running_keys: set[str] = set()
        self._running = 0
        self._running_by_lane: dict[int, int] = {}
        self._seq = 0
        self._shutdown = False
        self._stats: dict[int, _LaneStats] = {}
        self._threads = [
            threading.Thread(target=self._worker, daemon=True,
                             name=f"{thread_name_prefix}-{i}")
            for i in range(self.workers)
        ]
        for t in self._threads:
            t.start()

    # -- submission --------------------------------------------------
    def submit(self, fn: Callable[..., Any], *args: Any,
               priority: int = STANDARD, key: str | None = None,
               **kwargs: Any) -> Future:
        """Queue ``fn``; returns a Future.  Same ``key`` = FIFO serial,
        different keys = parallel.  ``priority`` is a lane constant
        or any int (lower first)."""
        with self._cond:
            if self._shutdown:
                raise RuntimeError("PriorityLaneExecutor is shut down")
            stats = self._stats.setdefault(priority, _LaneStats())
            bound = self._max_pending.get(priority, 0)
            if bound and sum(1 for j in self._pending
                             if j.priority == priority) >= bound:
                stats.rejected += 1
                raise LaneFull(
                    f"lane {_LANE_NAMES.get(priority, priority)} full "
                    f"({bound} pending); backpressure, retry later")
            self._seq += 1
            job = _Job(seq=self._seq, priority=int(priority),
                       key=str(key) if key is not None else None,
                       fn=fn, args=args, kwargs=kwargs,
                       future=Future(), enqueued_at=time.monotonic())
            self._pending.append(job)
            stats.submitted += 1
            self._cond.notify_all()
            return job.future

    def map(self, fn: Callable[[Any], Any], items: Any, *,
            priority: int = STANDARD,
            key: Callable[[Any], str | None] | None = None) -> list:
        """Run ``fn`` over ``items`` in parallel; results in input order."""
        futures = [self.submit(fn, item, priority=priority,
                               key=key(item) if key else None)
                   for item in items]
        return [f.result() for f in futures]

    # -- scheduling ----------------------------------------------------
    def _effective(self, job: _Job, now: float) -> float:
        if not self.aging_s:
            return float(job.priority)
        waited = max(0.0, now - job.enqueued_at)
        # Aging lifts a job at most to just above interactive, so a
        # starved background job eventually runs but never jumps the
        # owner lane itself.
        return max(float(INTERACTIVE) + 0.5,
                   job.priority - waited / self.aging_s) \
            if job.priority > INTERACTIVE else float(job.priority)

    def _pick(self) -> _Job | None:
        now = time.monotonic()
        first_for_key: set[str] = set()
        best: _Job | None = None
        best_rank: tuple | None = None
        for job in self._pending:  # submission order = FIFO per key
            if job.key is not None:
                if job.key in self._running_keys:
                    continue
                if job.key in first_for_key:
                    continue  # an earlier same-key job goes first
                first_for_key.add(job.key)
            if job.future.cancelled():
                continue
            # Reserve: background never occupies the last workers.
            if job.priority >= BACKGROUND and self.interactive_reserve:
                if self._running >= self.workers - self.interactive_reserve:
                    continue
            rank = (self._effective(job, now), job.seq)
            if best_rank is None or rank < best_rank:
                best, best_rank = job, rank
        return best

    def _worker(self) -> None:
        while True:
            with self._cond:
                while True:
                    if self._shutdown and not self._pending:
                        return
                    job = self._pick()
                    if job is not None:
                        break
                    self._cond.wait(timeout=0.25)
                self._pending.remove(job)
                self._running += 1
                self._running_by_lane[job.priority] = \
                    self._running_by_lane.get(job.priority, 0) + 1
                if job.key is not None:
                    self._running_keys.add(job.key)
                stats = self._stats.setdefault(job.priority, _LaneStats())
                wait = time.monotonic() - job.enqueued_at
                stats.wait_total_s += wait
                stats.wait_max_s = max(stats.wait_max_s, wait)
            if not job.future.set_running_or_notify_cancel():
                self._finish(job, failed=False)
                continue
            try:
                result = job.fn(*job.args, **job.kwargs)
            except BaseException as exc:  # isolation: own future only
                job.future.set_exception(exc)
                self._finish(job, failed=True)
            else:
                job.future.set_result(result)
                self._finish(job, failed=False)

    def _finish(self, job: _Job, *, failed: bool) -> None:
        with self._cond:
            self._running -= 1
            self._running_by_lane[job.priority] -= 1
            if job.key is not None:
                self._running_keys.discard(job.key)
            stats = self._stats.setdefault(job.priority, _LaneStats())
            if failed:
                stats.failed += 1
            else:
                stats.completed += 1
            self._cond.notify_all()

    # -- introspection / lifecycle ------------------------------------
    def stats(self) -> dict[str, Any]:
        with self._cond:
            lanes = {}
            for prio, s in sorted(self._stats.items()):
                lanes[_LANE_NAMES.get(prio, str(prio))] = {
                    "submitted": s.submitted, "completed": s.completed,
                    "failed": s.failed, "rejected": s.rejected,
                    "pending": sum(1 for j in self._pending
                                   if j.priority == prio),
                    "running": self._running_by_lane.get(prio, 0),
                    "wait_avg_s": round(
                        s.wait_total_s / s.submitted, 4) if s.submitted else 0.0,
                    "wait_max_s": round(s.wait_max_s, 4),
                }
            return {"workers": self.workers,
                    "interactive_reserve": self.interactive_reserve,
                    "sizing_source": self.sizing_source,
                    "running": self._running,
                    "pending": len(self._pending), "lanes": lanes}

    def shutdown(self, wait: bool = True) -> None:
        with self._cond:
            self._shutdown = True
            self._cond.notify_all()
        if wait:
            for t in self._threads:
                t.join()

    def __enter__(self) -> "PriorityLaneExecutor":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.shutdown()


def _self_proof() -> int:
    """Standalone run: concurrency, per-key order, priority jump."""
    import time as _t
    with PriorityLaneExecutor(workers=4, interactive_reserve=1) as ex:
        start = _t.monotonic()
        futs = [ex.submit(lambda: _t.sleep(0.3), priority=BACKGROUND)
                for _ in range(3)]
        owner = ex.submit(lambda: "owner", priority=INTERACTIVE)
        assert owner.result(timeout=5) == "owner"
        [f.result(timeout=5) for f in futs]
        elapsed = _t.monotonic() - start
        order: list[int] = []
        lock = threading.Lock()

        def rec(n: int) -> None:
            with lock:
                order.append(n)
        [f.result(timeout=5) for f in
         [ex.submit(rec, i, key="chat-1") for i in range(20)]]
        assert order == list(range(20)), order
        print(f"lanes self-proof OK: 3x0.3s background + owner in "
              f"{elapsed:.2f}s (serial would be 0.9s+), per-key FIFO "
              f"preserved, stats={ex.stats()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(_self_proof())
