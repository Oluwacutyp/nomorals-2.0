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
    "INTERACTIVE", "STANDARD", "BACKGROUND", "IDLE", "IDLE_CATEGORIES",
    "LaneFull", "PriorityLaneExecutor", "default_workers",
    "default_reserve", "VirtualCore", "VirtualCPUFarm",
]

#: Lane priorities; lower runs first.  Any int is accepted.
INTERACTIVE = 0
STANDARD = 10
BACKGROUND = 20
#: Idle work: useful-but-deferrable (prefetch/index/eval/learning/
#: cache-warm/speculative).  Runs only in otherwise-idle slices,
#: cooperative + preemptible, never ahead of owner/standard work.
IDLE = 30

#: The only labels idle work may carry — no busywork for metrics.
IDLE_CATEGORIES = ("prefetch", "indexing", "evals", "learning",
                   "cache_warming", "speculative")

_LANE_NAMES = {INTERACTIVE: "interactive", STANDARD: "standard",
               BACKGROUND: "background", IDLE: "idle"}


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


# ── Virtual CPU farm ─────────────────────────────────────────────────
# Stephanie's directive: vCPU + farms assisting systems with even
# smaller threads — more space and lanes than the physical host has.
# A VirtualCore is a cheap logical core (a runqueue + accounting, no
# thread): one per department / group / command, created on demand,
# unbounded by default.  Many virtual cores are time-sliced onto few
# physical worker threads (1-2 on a tiny host) by stride scheduling
# with aging; idle physical workers steal from busier virtual cores.
# The owner lane is a reserved, parked thread (plus on-demand owner
# overflow) so owner work never waits behind farm/background/idle
# work even on a 1-thread host.  Idle work (IDLE lane) is cooperative
# generator work sliced by quantum: it fills otherwise-idle slices
# and yields the moment real work arrives — labelled by category,
# never busywork.  Capability is invariant: the same virtual cores,
# lanes, ordering and features exist on 1 thread as on 32; only
# scheduling width adapts.  Honest limit: Python threads share the
# GIL, so virtual cores multiply *lanes/space* and IO/cooperative
# concurrency, not raw CPU parallelism — that comes from borrowing
# process-pool / mesh-peer capacity (workspace.remote_vcpu.BorrowFarm).


@dataclass
class VirtualCore:
    """One logical core: runqueue + fairness/accounting state.

    No thread of its own — that is the point.  100 groups get 100 of
    these on a 2-thread host for the cost of 100 deques."""

    name: str
    weight: float = 1.0
    max_pending: int = 0            # 0 = unbounded (owner sovereignty)
    home_worker: int = 0            # locality hint; stealing overrides
    pass_value: float = 0.0         # stride-scheduling virtual time
    pending: list = field(default_factory=list)
    running: int = 0
    submitted: int = 0
    completed: int = 0
    failed: int = 0
    rejected: int = 0
    stolen_in: int = 0
    stolen_out: int = 0
    slices: int = 0
    busy_s: float = 0.0
    idle_busy_s: float = 0.0
    wait_total_s: float = 0.0
    wait_max_s: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name, "weight": self.weight,
            "home_worker": self.home_worker,
            "pending": len(self.pending), "running": self.running,
            "submitted": self.submitted, "completed": self.completed,
            "failed": self.failed, "rejected": self.rejected,
            "stolen_in": self.stolen_in, "stolen_out": self.stolen_out,
            "slices": self.slices, "busy_s": round(self.busy_s, 4),
            "idle_busy_s": round(self.idle_busy_s, 4),
            "wait_avg_s": round(self.wait_total_s / self.submitted, 4)
            if self.submitted else 0.0,
            "wait_max_s": round(self.wait_max_s, 4),
            "max_pending": self.max_pending,
        }


@dataclass
class _FarmJob:
    seq: int
    priority: int
    key: str | None
    vcore: str
    fn: Callable[..., Any] | None
    args: tuple
    kwargs: dict
    future: Future
    enqueued_at: float
    label: str = ""
    kind: str = "work"              # work | idle:<category> | owner
    cost: float = 1.0
    generator: Any = None           # cooperative job state
    cooperative: bool = False
    slices: int = 0
    first_started_at: float | None = None


class VirtualCPUFarm:
    """Many virtual cores time-sliced onto few physical threads.

    ``physical_threads`` is the farm width (1-2 simulates / serves a
    tiny host).  The owner lane adds one parked reserved thread —
    counted honestly in :meth:`stats` — plus ephemeral overflow
    threads when the owner submits while the reserved lane is busy
    (owner unlimited; ``owner_overflow=False`` disables).  Virtual
    cores are created on demand by name (``group:<id>``,
    ``dept:<name>``, ``cmd:<name>``, ``idle:<category>``) or via
    :meth:`core`.  Per-key FIFO holds farm-wide; different keys and
    different virtual cores never queue behind each other beyond
    physical width.  Aging promotes waiting work band by band (idle
    caps at BACKGROUND, background caps below INTERACTIVE) so nothing
    starves, and the owner is never jumped.
    """

    def __init__(
        self,
        physical_threads: int = 2,
        *,
        quantum_s: float = 0.005,
        aging_s: float = 5.0,
        default_max_pending: int = 1000,
        owner_overflow: bool = True,
        thread_name_prefix: str = "nm-vfarm",
    ) -> None:
        self.physical_threads = max(1, int(physical_threads))
        self.quantum_s = max(0.0005, float(quantum_s))
        self.aging_s = max(0.0, float(aging_s))
        self.default_max_pending = max(0, int(default_max_pending))
        self.owner_overflow = bool(owner_overflow)
        self._cond = threading.Condition()
        self._cores: dict[str, VirtualCore] = {}
        self._pending: list[_FarmJob] = []
        self._running_keys: set[str] = set()
        self._held_keys: set[str] = set()   # cooperative, between slices
        self._seq = 0
        self._shutdown = False
        self._started_at = time.monotonic()
        self._window_start = self._started_at
        self._worker_busy_s = [0.0] * self.physical_threads
        self._worker_jobs = [0] * self.physical_threads
        self._owner_busy_s = 0.0
        self._owner_jobs = 0
        self._owner_running = 0
        self._owner_overflow_threads = 0
        self._busy_by_kind: dict[str, float] = {}
        self._steals = 0
        self._preemptions = 0
        self._idle_slices = 0
        self._waits: list[float] = []
        self._owner_waits: list[float] = []
        self.core("owner", max_pending=0)
        self.core("default")
        self._threads = [
            threading.Thread(target=self._worker, args=(i,), daemon=True,
                             name=f"{thread_name_prefix}-{i}")
            for i in range(self.physical_threads)
        ]
        self._owner_thread = threading.Thread(
            target=self._worker, args=(-1,), daemon=True,
            name=f"{thread_name_prefix}-owner")
        for t in [*self._threads, self._owner_thread]:
            t.start()

    # -- virtual cores -------------------------------------------------
    def core(self, name: str, *, weight: float = 1.0,
             max_pending: int | None = None) -> VirtualCore:
        """Get or create a virtual core.  Cheap; no thread spawned."""
        name = str(name or "default")
        with self._cond:
            existing = self._cores.get(name)
            if existing is not None:
                return existing
            # New cores start at the current minimum pass: no catch-up
            # burst, no penalty for arriving late.
            start_pass = min((c.pass_value for c in self._cores.values()),
                             default=0.0)
            core = VirtualCore(
                name=name, weight=max(0.01, float(weight)),
                max_pending=(self.default_max_pending
                             if max_pending is None
                             else max(0, int(max_pending))),
                home_worker=len(self._cores) % self.physical_threads,
                pass_value=start_pass)
            if name == "owner":
                core.max_pending = 0
            self._cores[name] = core
            return core

    def cores(self) -> list[VirtualCore]:
        with self._cond:
            return list(self._cores.values())

    @staticmethod
    def vcore_name(*, vcore: str = "", group: str = "",
                   department: str = "", command: str = "") -> str:
        if vcore:
            return str(vcore)
        if group:
            return f"group:{group}"
        if department:
            return f"dept:{department}"
        if command:
            return f"cmd:{command}"
        return "default"

    def capability_manifest(self) -> dict[str, Any]:
        """Capability invariant: identical on any physical width.

        Only ``physical_threads`` (scheduling width) differs between
        a 1-thread phone and a workstation — same virtual cores,
        lanes, ordering, idle categories, owner guarantee."""
        return {
            "virtual_cores": "unbounded, on demand per group/dept/cmd",
            "lanes": ["interactive(owner)", "standard", "background",
                      "idle"],
            "per_key_fifo": True, "work_stealing": True,
            "time_slicing": "cooperative quantum + stride fairness",
            "aging_anti_starvation": True,
            "owner_reserved_lane": True, "owner_unlimited": True,
            "backpressure_per_vcore": True,
            "idle_categories": list(IDLE_CATEGORIES),
            "borrow_capacity": "process-pool / mesh peers via BorrowFarm",
            "physical_threads": self.physical_threads,
        }

    # -- submission ------------------------------------------------------
    def submit(self, fn: Callable[..., Any], *args: Any,
               vcore: str = "", group: str = "", department: str = "",
               command: str = "", priority: int = STANDARD,
               key: str | None = None, label: str = "",
               kind: str = "work", cost: float = 1.0,
               weight: float | None = None,
               max_pending: int | None = None,
               **kwargs: Any) -> Future:
        name = self.vcore_name(vcore=vcore, group=group,
                               department=department, command=command)
        if int(priority) <= INTERACTIVE:
            name = "owner" if not vcore else name
            kind = "owner" if kind == "work" else kind
        return self._enqueue(fn, args, kwargs, vcore=name,
                             priority=int(priority), key=key, label=label,
                             kind=kind, cost=cost, weight=weight,
                             max_pending=max_pending)

    def submit_owner(self, fn: Callable[..., Any], *args: Any,
                     key: str | None = None, label: str = "",
                     **kwargs: Any) -> Future:
        """Owner work: reserved lane, unbounded, never behind farm."""
        return self._enqueue(fn, args, kwargs, vcore="owner",
                             priority=INTERACTIVE, key=key, label=label,
                             kind="owner", cost=1.0, weight=None,
                             max_pending=0)

    def submit_cooperative(self, work: Any, *args: Any,
                           vcore: str = "", group: str = "",
                           department: str = "", command: str = "",
                           priority: int = STANDARD,
                           key: str | None = None, label: str = "",
                           kind: str = "work", **kwargs: Any) -> Future:
        """Cooperative time-sliced work.

        ``work`` is a generator or a callable returning one; each
        ``yield`` is a slice boundary.  A slice runs at most
        ``quantum_s`` before the job requeues behind other virtual
        cores (and instantly behind owner/standard arrivals), so a
        long job on a 1-thread host never monopolises the thread.
        The generator's return value resolves the Future."""
        gen = work(*args, **kwargs) if callable(work) else work
        if not hasattr(gen, "__next__"):
            raise TypeError("cooperative work must be a generator or "
                            "a callable returning one")
        name = self.vcore_name(vcore=vcore, group=group,
                               department=department, command=command)
        return self._enqueue(None, (), {}, vcore=name,
                             priority=int(priority), key=key, label=label,
                             kind=kind, cost=1.0, weight=None,
                             max_pending=None, generator=gen)

    def submit_idle(self, work: Any, *args: Any, category: str,
                    label: str = "", key: str | None = None,
                    **kwargs: Any) -> Future:
        """Useful idle work, labelled by category, preemptible.

        Must be cooperative (generator): idle work yields its slice
        the moment owner/standard work is waiting.  Unlabelled or
        non-cooperative idle work is refused — no busywork, and no
        idle job that cannot be preempted."""
        if category not in IDLE_CATEGORIES:
            raise ValueError(
                f"idle category {category!r} not in {IDLE_CATEGORIES}; "
                "idle work must be labelled useful work")
        gen = work(*args, **kwargs) if callable(work) else work
        if not hasattr(gen, "__next__"):
            raise TypeError("idle work must be cooperative (generator) "
                            "so it can yield instantly to real work")
        return self._enqueue(
            None, (), {}, vcore=f"idle:{category}", priority=IDLE,
            key=key, label=label or category, kind=f"idle:{category}",
            cost=1.0, weight=None, max_pending=None, generator=gen)

    def _enqueue(self, fn, args, kwargs, *, vcore, priority, key, label,
                 kind, cost, weight, max_pending, generator=None) -> Future:
        with self._cond:
            if self._shutdown:
                raise RuntimeError("VirtualCPUFarm is shut down")
            core = self.core(vcore, weight=weight or 1.0,
                             max_pending=max_pending)
            if weight:
                core.weight = max(0.01, float(weight))
            bound = 0 if priority <= INTERACTIVE else core.max_pending
            if bound and len(core.pending) >= bound:
                core.rejected += 1
                raise LaneFull(
                    f"virtual core {vcore} full ({bound} pending); "
                    "backpressure, retry later or borrow capacity")
            self._seq += 1
            job = _FarmJob(
                seq=self._seq, priority=int(priority),
                key=str(key) if key is not None else None, vcore=vcore,
                fn=fn, args=args, kwargs=kwargs, future=Future(),
                enqueued_at=time.monotonic(), label=label, kind=kind,
                cost=max(0.01, float(cost)), generator=generator,
                cooperative=generator is not None)
            core.submitted += 1
            # Owner overflow: reserved lane busy + owner submits again
            # -> ephemeral thread now, never a queue behind anything.
            if (priority <= INTERACTIVE and self.owner_overflow
                    and self._owner_running > 0
                    and not self._key_blocked_locked(job)
                    and not any(j.priority <= INTERACTIVE
                                and j.key == job.key and job.key
                                for j in self._pending)):
                self._owner_running += 1
                self._owner_overflow_threads += 1
                if job.key is not None:
                    self._running_keys.add(job.key)
                core.running += 1
                threading.Thread(target=self._run_job, args=(job, -1),
                                 daemon=True,
                                 name="nm-vfarm-owner-overflow").start()
                return job.future
            self._pending.append(job)
            core.pending.append(job)
            self._cond.notify_all()
            return job.future

    def _key_blocked_locked(self, job: _FarmJob) -> bool:
        if job.key is None:
            return False
        if job.key in self._running_keys or job.key in self._held_keys:
            return True
        return any(j.key == job.key and j.seq < job.seq
                   for j in self._pending)

    # -- scheduling --------------------------------------------------------
    def _effective(self, job: _FarmJob, now: float) -> float:
        if job.priority <= INTERACTIVE or not self.aging_s:
            return float(job.priority)
        waited = max(0.0, now - job.enqueued_at)
        cap = float(BACKGROUND) if job.priority >= IDLE \
            else float(INTERACTIVE) + 0.5
        return max(cap, job.priority - waited / self.aging_s)

    def _pick_locked(self, worker: int) -> _FarmJob | None:
        now = time.monotonic()
        first_for_key: set[str] = set()
        eligible: list[_FarmJob] = []
        for job in sorted(self._pending, key=lambda j: j.seq):
            if job.key is not None:
                if job.key in first_for_key:
                    continue
                first_for_key.add(job.key)
                if (job.key in self._running_keys
                        or (job.key in self._held_keys
                            and not job.cooperative)):
                    continue
                if job.key in self._held_keys and job.slices == 0:
                    continue
            if job.future.cancelled():
                continue
            owner_job = job.priority <= INTERACTIVE
            if worker == -1 and not owner_job:
                continue
            if worker >= 0 and owner_job:
                continue
            eligible.append(job)
        if not eligible:
            return None

        def rank(job: _FarmJob) -> tuple:
            core = self._cores[job.vcore]
            band = int(self._effective(job, now) // 10)
            return (band, core.pass_value, self._effective(job, now),
                    job.seq)

        best = min(eligible, key=rank)
        if worker >= 0:
            # Locality: a home-core job in the same band wins over a
            # foreign one; otherwise steal the global best (that is
            # how a skewed vcore balances across physical workers).
            home = [j for j in eligible
                    if self._cores[j.vcore].home_worker == worker]
            if home:
                home_best = min(home, key=rank)
                if rank(home_best)[0] == rank(best)[0]:
                    best = home_best
            core = self._cores[best.vcore]
            if core.home_worker != worker:
                core.stolen_out += 1
                self._steals += 1
                # stolen_in is credited to the stealing worker's
                # busiest home core accounting via farm total; per-core
                # stolen_in tracks jobs this core's home worker took
                # from elsewhere when it next picks — approximated by
                # crediting the victim's counterpart below.
                for c in self._cores.values():
                    if c.home_worker == worker:
                        c.stolen_in += 1
                        break
        return best

    def _worker(self, worker: int) -> None:
        while True:
            with self._cond:
                while True:
                    if self._shutdown and not self._pending:
                        return
                    job = self._pick_locked(worker)
                    if job is not None:
                        break
                    if self._shutdown and worker == -1 and not any(
                            j.priority <= INTERACTIVE
                            for j in self._pending):
                        return
                    self._cond.wait(timeout=0.25)
                self._pending.remove(job)
                core = self._cores[job.vcore]
                if job in core.pending:
                    core.pending.remove(job)
                core.running += 1
                core.pass_value += job.cost / core.weight
                if job.key is not None:
                    self._running_keys.add(job.key)
                    self._held_keys.discard(job.key)
                if worker == -1:
                    self._owner_running += 1
            self._run_job(job, worker)

    def _real_work_waiting_locked(self) -> bool:
        return any(j.priority < IDLE and not j.future.cancelled()
                   for j in self._pending)

    def _run_job(self, job: _FarmJob, worker: int) -> None:
        core = self._cores[job.vcore]
        started = time.monotonic()
        if job.first_started_at is None:
            job.first_started_at = started
            wait = started - job.enqueued_at
            with self._cond:
                core.wait_total_s += wait
                core.wait_max_s = max(core.wait_max_s, wait)
                self._waits.append(wait)
                if job.priority <= INTERACTIVE:
                    self._owner_waits.append(wait)
        if job.slices == 0 and not job.future.set_running_or_notify_cancel():
            self._finish(job, worker, started, failed=False)
            return
        if not job.cooperative:
            try:
                result = job.fn(*job.args, **job.kwargs)  # type: ignore[misc]
            except BaseException as exc:  # isolation: own future only
                if not job.future.done():
                    job.future.set_exception(exc)
                self._finish(job, worker, started, failed=True)
            else:
                if not job.future.done():
                    job.future.set_result(result)
                self._finish(job, worker, started, failed=False)
            return
        # Cooperative slice: run yields until quantum expires or real
        # work arrives (idle preemption), then requeue.  The key is
        # held across slices so per-key FIFO completion order holds.
        deadline = started + self.quantum_s
        try:
            while True:
                try:
                    next(job.generator)
                except StopIteration as done:
                    if not job.future.done():
                        job.future.set_result(done.value)
                    self._finish(job, worker, started, failed=False)
                    return
                job.slices += 1
                now = time.monotonic()
                if job.future.cancelled():
                    self._finish(job, worker, started, failed=False)
                    return
                preempt = False
                if job.priority >= IDLE:
                    with self._cond:
                        preempt = self._real_work_waiting_locked()
                if preempt or now >= deadline:
                    with self._cond:
                        if preempt:
                            self._preemptions += 1
                        self._account_slice_locked(job, worker, started)
                        core.running -= 1
                        core.slices += 1
                        if job.priority >= IDLE:
                            self._idle_slices += 1
                        if worker == -1:
                            self._owner_running -= 1
                        if job.key is not None:
                            self._running_keys.discard(job.key)
                            self._held_keys.add(job.key)
                        # Requeue: enqueued_at refreshes so aging does
                        # not let a sliced job hog its band forever;
                        # seq is preserved for per-key FIFO.
                        job.enqueued_at = now
                        self._pending.append(job)
                        core.pending.append(job)
                        self._cond.notify_all()
                    return
        except BaseException as exc:  # noqa: BLE001 - own future only
            if not job.future.done():
                job.future.set_exception(exc)
            self._finish(job, worker, started, failed=True)

    def _account_slice_locked(self, job: _FarmJob, worker: int,
                              started: float) -> None:
        busy = time.monotonic() - started
        core = self._cores[job.vcore]
        core.busy_s += busy
        if job.priority >= IDLE:
            core.idle_busy_s += busy
        self._busy_by_kind[job.kind] = \
            self._busy_by_kind.get(job.kind, 0.0) + busy
        if worker == -1:
            self._owner_busy_s += busy
        elif 0 <= worker < self.physical_threads:
            self._worker_busy_s[worker] += busy

    def _finish(self, job: _FarmJob, worker: int, started: float,
                *, failed: bool) -> None:
        with self._cond:
            self._account_slice_locked(job, worker, started)
            core = self._cores[job.vcore]
            core.running -= 1
            core.slices += job.slices
            if failed:
                core.failed += 1
            else:
                core.completed += 1
            if worker == -1:
                self._owner_running -= 1
                self._owner_jobs += 1
            elif 0 <= worker < self.physical_threads:
                self._worker_jobs[worker] += 1
            if job.key is not None:
                self._running_keys.discard(job.key)
                self._held_keys.discard(job.key)
            self._cond.notify_all()

    # -- introspection -----------------------------------------------------
    def pending_count(self, *, include_idle: bool = True) -> int:
        with self._cond:
            return sum(1 for j in self._pending
                       if include_idle or j.priority < IDLE)

    def utilization(self) -> dict[str, Any]:
        """Busy/idle accounting since start or last window mark.

        ``idle_pct`` is physical farm capacity not executing;
        ``idle_work_share`` is how much of the busy time was labelled
        idle work filling otherwise-idle slices (useful work, not
        busywork — categories are in ``busy_by_kind_s``)."""
        with self._cond:
            now = time.monotonic()
            window = max(0.001, now - self._window_start)
            farm_busy = sum(self._worker_busy_s)
            capacity = window * self.physical_threads
            busy_pct = min(100.0, 100.0 * farm_busy / capacity)
            idle_work = sum(v for k, v in self._busy_by_kind.items()
                            if k.startswith("idle:"))
            return {
                "window_s": round(window, 3),
                "physical_threads": self.physical_threads,
                "owner_reserved_threads": 1,
                "owner_overflow_threads": self._owner_overflow_threads,
                "virtual_cores": len(self._cores),
                "busy_pct": round(busy_pct, 2),
                "idle_pct": round(100.0 - busy_pct, 2),
                "farm_busy_s": round(farm_busy, 4),
                "owner_busy_s": round(self._owner_busy_s, 4),
                "idle_work_busy_s": round(idle_work, 4),
                "idle_work_share_of_busy_pct": round(
                    100.0 * idle_work / farm_busy, 2) if farm_busy else 0.0,
                "busy_by_kind_s": {k: round(v, 4) for k, v in
                                   sorted(self._busy_by_kind.items())},
                "worker_busy_s": [round(v, 4)
                                  for v in self._worker_busy_s],
                "worker_jobs": list(self._worker_jobs),
                "owner_jobs": self._owner_jobs,
                "pending": len(self._pending),
                "pending_real": sum(1 for j in self._pending
                                    if j.priority < IDLE),
                "pending_idle": sum(1 for j in self._pending
                                    if j.priority >= IDLE),
                "steals": self._steals,
                "preemptions": self._preemptions,
                "idle_slices": self._idle_slices,
            }

    def mark_utilization_window(self) -> dict[str, Any]:
        """Return utilization so far and reset the window (before/after)."""
        snap = self.utilization()
        with self._cond:
            self._window_start = time.monotonic()
            self._worker_busy_s = [0.0] * self.physical_threads
            self._owner_busy_s = 0.0
            self._busy_by_kind = {}
        return snap

    @staticmethod
    def _pct(values: list[float], q: float) -> float:
        if not values:
            return 0.0
        ordered = sorted(values)
        return ordered[min(len(ordered) - 1, int(q * len(ordered)))]

    def stats(self) -> dict[str, Any]:
        with self._cond:
            cores = {name: c.to_dict()
                     for name, c in sorted(self._cores.items())}
            waits = list(self._waits)
            owner_waits = list(self._owner_waits)
        return {
            "physical_threads": self.physical_threads,
            "total_threads": self.physical_threads + 1
            + self._owner_overflow_threads,
            "virtual_cores": len(cores),
            "quantum_s": self.quantum_s, "aging_s": self.aging_s,
            "capability": self.capability_manifest(),
            "utilization": self.utilization(),
            "wait_p50_ms": round(1000 * self._pct(waits, 0.50), 3),
            "wait_p95_ms": round(1000 * self._pct(waits, 0.95), 3),
            "wait_max_ms": round(1000 * max(waits, default=0.0), 3),
            "owner_wait_p95_ms": round(
                1000 * self._pct(owner_waits, 0.95), 3),
            "owner_wait_max_ms": round(
                1000 * max(owner_waits, default=0.0), 3),
            "cores": cores,
        }

    def shutdown(self, wait: bool = True) -> None:
        with self._cond:
            self._shutdown = True
            self._cond.notify_all()
        if wait:
            for t in [*self._threads, self._owner_thread]:
                t.join(timeout=10)

    def __enter__(self) -> "VirtualCPUFarm":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.shutdown()
