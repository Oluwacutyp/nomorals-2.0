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

Wave 16 — department pools ride the farm: a
:class:`PriorityLaneExecutor` is now an *adapter* over the shared
:class:`VirtualCPUFarm` by default, so every existing department
pool (132 construction sites) executes on its department virtual
core instead of spawning private threads, with identical pool
semantics (concurrency cap, interactive reserve, per-key FIFO,
aging, per-lane backpressure) enforced by the adapter before
dispatch.  Per-department opt-out (``farm=False`` constructor arg,
``NM_DEPT_FARM=off``, ``NM_DEPT_FARM_ONLY=`` / ``NM_DEPT_FARM_EXCLUDE=``)
and honest private-thread fallback when the farm cannot be built or
dies keep every department sovereign — Devon is never caged by the
farm, and a department that wants its own threads keeps them.

Standalone: ``python -m nomorals.core.lanes`` runs a self-proof
(concurrency, ordering, priority jump) and prints the result.
"""
from __future__ import annotations

import os
import sys
import threading
import time
import weakref
from concurrent.futures import Future
from dataclasses import dataclass, field
from typing import Any, Callable

__all__ = [
    "INTERACTIVE", "STANDARD", "BACKGROUND", "IDLE", "IDLE_CATEGORIES",
    "LaneFull", "PriorityLaneExecutor", "default_workers",
    "default_reserve", "VirtualCore", "VirtualCPUFarm",
    "get_shared_farm", "peek_shared_farm", "shutdown_shared_farm",
    "department_pool_stats", "department_farm_mode",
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
    label: str = ""
    category: str = ""          # idle category when priority >= IDLE
    slot: bool = True           # consumes a pool concurrency slot
    started: bool = False
    accounted: bool = True      # False for internal idle-slice jobs


@dataclass
class _LaneStats:
    submitted: int = 0
    completed: int = 0
    failed: int = 0
    rejected: int = 0
    wait_total_s: float = 0.0
    wait_max_s: float = 0.0


_POOL_SEQ_LOCK = threading.Lock()
_POOL_SEQ = 0


def _next_pool_uid() -> int:
    global _POOL_SEQ
    with _POOL_SEQ_LOCK:
        _POOL_SEQ += 1
        return _POOL_SEQ


def _env_list(name: str) -> set[str]:
    return {part.strip().lower() for part in
            os.environ.get(name, "").split(",") if part.strip()}


def department_farm_mode(department: str = "") -> tuple[bool, str]:
    """Auto-mode farm decision for one department (owner sovereignty).

    Default: farm — departments feed the shared virtual cores
    instead of spawning private threads.  The owner can flip the
    whole system private (``NM_DEPT_FARM=off``), restrict migration
    to an opt-in list (``NM_DEPT_FARM_ONLY=accounts,finance``), or
    exempt named departments (``NM_DEPT_FARM_EXCLUDE=...``).  An
    explicit ``farm=`` constructor argument beats all of these."""
    dept = str(department or "").strip().lower()
    mode = os.environ.get("NM_DEPT_FARM", "").strip().lower()
    if mode in ("0", "off", "no", "false", "private", "none"):
        return False, "NM_DEPT_FARM=off (owner kill switch)"
    only = _env_list("NM_DEPT_FARM_ONLY")
    if only and dept not in only:
        return False, f"not in NM_DEPT_FARM_ONLY opt-in list"
    if dept and dept in _env_list("NM_DEPT_FARM_EXCLUDE"):
        return False, "in NM_DEPT_FARM_EXCLUDE opt-out list"
    return True, "shared farm (default)"


def _derive_department(explicit: str, thread_name_prefix: str) -> str:
    """Department identity for the virtual core / opt-in lists.

    Explicit ``department=`` wins; else the pool's thread-name
    prefix (``nm-accounts-dept`` -> ``accounts``); else the calling
    module (``nomorals.finance.department`` -> ``finance``), so all
    132 existing construction sites get a stable identity with no
    call-site edits."""
    if explicit:
        return str(explicit).strip().lower()
    prefix = str(thread_name_prefix or "").strip().lower()
    if prefix not in ("", "nm-lane", "lane", "nm"):
        name = prefix[3:] if prefix.startswith("nm-") else prefix
        for suffix in ("-department", "-dept", "-lane", "-owner",
                       "-batch", "-qa"):
            if name.endswith(suffix) and len(name) > len(suffix):
                name = name[: -len(suffix)]
                break
        if name:
            return name
    frame = sys._getframe(1)
    try:
        while frame is not None:
            module = str(frame.f_globals.get("__name__", ""))
            if module != __name__ and not module.startswith(
                    "nomorals.core.lanes"):
                parts = module.split(".")
                if parts[0] == "nomorals" and len(parts) > 1:
                    return parts[1]
                return parts[-1] or "default"
            frame = frame.f_back
    finally:
        del frame
    return "default"


class PriorityLaneExecutor:
    """Concurrent executor with priority lanes and per-key FIFO.

    Wave 16 adapter: by default this pool has **no private
    threads** — it enforces its own semantics (``workers``
    concurrency cap, interactive reserve, per-key FIFO, aging,
    per-lane ``max_pending`` backpressure) in its queue, then
    dispatches eligible jobs onto the shared
    :class:`VirtualCPUFarm` department virtual core
    (``dept:<department>``, stride-weighted by pool cap).  Owner
    (INTERACTIVE) jobs dispatch to the farm's reserved owner lane
    and bypass a full pool cap — the owner never waits behind
    standard/background saturation — except in an explicitly
    serial pool (``workers=1, interactive_reserve=0``), where
    serial execution is the department's own correctness
    invariant, and except behind an earlier same-key job, where
    FIFO is the invariant.  Keys are namespaced per pool instance
    on the farm, so two departments using ``key="chat-1"`` never
    serialise against each other.

    ``farm=False`` keeps private threads (per-department opt-out);
    ``farm=True`` forces the shared farm; ``farm=<VirtualCPUFarm>``
    injects a farm; ``farm_factory=`` is a construction seam.  If
    the farm cannot be built, or dies under a live pool, the pool
    falls back to private threads and says so in
    :meth:`stats` (``backend="private-fallback"`` + reason) —
    work is never lost and farm semantics are never faked.
    ``shutdown()`` never shuts down the shared farm."""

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
        department: str = "",
        farm: Any = None,
        farm_factory: Callable[..., Any] | None = None,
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
        self.thread_name_prefix = thread_name_prefix
        self.department = _derive_department(
            department, thread_name_prefix)
        self._uid = _next_pool_uid()
        self._cond = threading.Condition()
        self._pending: list[_Job] = []
        self._running_keys: set[str] = set()
        self._running = 0           # cap slots dispatched/running
        self._owner_running = 0     # owner-lane bypass jobs
        self._executing = 0
        self._dispatched_by_lane: dict[int, int] = {}
        self._seq = 0
        self._shutdown = False
        self._stats: dict[int, _LaneStats] = {}
        self._threads: list[threading.Thread] = []
        # -- backend selection: farm adapter vs private threads ----
        self._farm: Any = None
        self._shared_lease = False
        self.fallback_reason = ""
        self.backend_reason = ""
        if farm is False:
            self.backend = "private"
            self.backend_reason = "farm=False (department opt-out)"
        elif farm is not None and farm is not True:
            self._farm = farm
            self.backend = "farm"
            self.backend_reason = "injected VirtualCPUFarm"
        elif farm_factory is not None:
            try:
                self._farm = farm_factory()
                self.backend = "farm"
                self.backend_reason = "farm_factory"
            except Exception as exc:  # noqa: BLE001 - honest fallback
                self.backend = "private-fallback"
                self.fallback_reason = f"{type(exc).__name__}: {exc}"
        else:
            use_farm, reason = (True, "farm=True (forced)") \
                if farm is True else department_farm_mode(self.department)
            self.backend_reason = reason
            if use_farm:
                try:
                    self._farm = get_shared_farm()
                    self._shared_lease = True
                    self.backend = "farm"
                except Exception as exc:  # noqa: BLE001 - fallback
                    self.backend = "private-fallback"
                    self.fallback_reason = \
                        f"{type(exc).__name__}: {exc}"
            else:
                self.backend = "private"
        if self.backend == "farm":
            # Department virtual core: unbounded pending here —
            # backpressure is this adapter's per-lane bound, and
            # dispatch is capped by `workers`, so the farm queue
            # for one department stays shallow by construction.
            try:
                core = self._farm.core(f"dept:{self.department}",
                                       max_pending=0)
                core.max_pending = 0
            except Exception as exc:  # noqa: BLE001 - honest fallback
                self.backend = "private-fallback"
                self.fallback_reason = f"{type(exc).__name__}: {exc}"
                self._farm = None
                if self._shared_lease:
                    self._shared_lease = False
                    release_shared_farm()
        if self.backend != "farm":
            self._start_private_threads()
        _register_pool(self)

    # -- backend helpers ----------------------------------------------
    @property
    def using_farm(self) -> bool:
        return self.backend == "farm" and self._farm is not None

    @property
    def farm_vcore(self) -> str:
        return f"dept:{self.department}"

    def _start_private_threads(self) -> None:
        self._threads = [
            threading.Thread(target=self._worker, daemon=True,
                             name=f"{self.thread_name_prefix}-{i}")
            for i in range(self.workers)
        ]
        for t in self._threads:
            t.start()

    def _convert_to_private(self, reason: str,
                            requeue: list[_Job]) -> None:
        """Farm died under a live pool: private threads take over.

        ``requeue`` jobs were dispatched toward the farm but never
        accepted by it; they return to the head of the queue in
        submission order.  Jobs the farm already accepted finish
        there; their completion notifies the private workers."""
        with self._cond:
            if self.backend == "farm":
                self.backend = "private-fallback"
                self.fallback_reason = reason
                _cumulative("fallback_conversions", 1)
                if self._shared_lease:
                    self._shared_lease = False
                    release_shared_farm()
                self._farm = None
                self._start_private_threads()
            for job in sorted(requeue, key=lambda j: j.seq,
                              reverse=True):
                if job.slot:
                    self._running -= 1
                else:
                    self._owner_running -= 1
                self._dispatched_by_lane[job.priority] = max(
                    0, self._dispatched_by_lane.get(job.priority, 0) - 1)
                if job.key is not None:
                    self._running_keys.discard(job.key)
                self._pending.insert(0, job)
            self._cond.notify_all()

    # -- submission --------------------------------------------------
    def submit(self, fn: Callable[..., Any], *args: Any,
               priority: int = STANDARD, key: str | None = None,
               label: str = "", category: str = "",
               **kwargs: Any) -> Future:
        """Queue ``fn``; returns a Future.  Same ``key`` = FIFO serial,
        different keys = parallel.  ``priority`` is a lane constant
        or any int (lower first).  IDLE priority must carry a
        useful-work ``category`` (see :data:`IDLE_CATEGORIES`) —
        unlabelled idle work is refused, never busywork; prefer
        :meth:`submit_idle` for cooperative preemptible idle work."""
        if int(priority) >= IDLE and category not in IDLE_CATEGORIES:
            raise ValueError(
                f"idle work must be labelled with a category in "
                f"{IDLE_CATEGORIES}, got {category!r}")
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
                       future=Future(), enqueued_at=time.monotonic(),
                       label=label or getattr(fn, "__name__", ""),
                       category=category)
            self._pending.append(job)
            stats.submitted += 1
            backend = self.backend
            if backend != "farm":
                self._cond.notify_all()
        _cumulative(f"jobs_submitted_{'farm' if backend == 'farm' else 'private'}", 1)
        if backend == "farm":
            self._dispatch()
        return job.future

    def submit_idle(self, work: Any, *args: Any, category: str,
                    label: str = "", key: str | None = None,
                    **kwargs: Any) -> Future:
        """Labelled, cooperative, preemptible idle work for this
        department (prefetch/indexing/evals/learning/cache-warming/
        speculative).  On the farm it fills otherwise-idle slices
        and yields instantly to real work; it never consumes a
        pool concurrency slot and never delays the owner.  On the
        private fallback it runs in requeued IDLE-priority slices
        — labelled and accounted either way."""
        if category not in IDLE_CATEGORIES:
            raise ValueError(
                f"idle category {category!r} not in {IDLE_CATEGORIES}; "
                "idle work must be labelled useful work")
        gen = work(*args, **kwargs) if callable(work) else work
        if not hasattr(gen, "__next__"):
            raise TypeError("idle work must be cooperative (generator) "
                            "so it can yield instantly to real work")
        with self._cond:
            if self._shutdown:
                raise RuntimeError("PriorityLaneExecutor is shut down")
            stats = self._stats.setdefault(IDLE, _LaneStats())
            stats.submitted += 1
            backend = self.backend
        _cumulative(f"idle_submitted_{'farm' if backend == 'farm' else 'private'}", 1)
        if backend == "farm" and self._farm is not None:
            future = self._farm.submit_idle(
                gen, category=category,
                label=label or f"dept:{self.department}:{category}",
                key=(f"pool{self._uid}:{key}" if key else None))

            with self._cond:
                self._dispatched_by_lane[IDLE] = \
                    self._dispatched_by_lane.get(IDLE, 0) + 1

            def _idle_done(f: Future) -> None:
                with self._cond:
                    self._dispatched_by_lane[IDLE] = max(
                        0, self._dispatched_by_lane.get(IDLE, 0) - 1)
                    s = self._stats.setdefault(IDLE, _LaneStats())
                    if f.cancelled() or f.exception() is None:
                        s.completed += 1
                    else:
                        s.failed += 1
                    self._cond.notify_all()
            future.add_done_callback(_idle_done)
            return future
        # Private fallback: slice + requeue at IDLE priority.
        future = Future()

        def _slice() -> None:
            deadline = time.monotonic() + 0.005
            try:
                while True:
                    try:
                        next(gen)
                    except StopIteration as done:
                        if not future.done():
                            future.set_result(done.value)
                        with self._cond:
                            self._stats[IDLE].completed += 1
                            self._cond.notify_all()
                        return
                    if time.monotonic() >= deadline:
                        break
            except BaseException as exc:  # noqa: BLE001 - own future
                if not future.done():
                    future.set_exception(exc)
                with self._cond:
                    self._stats[IDLE].failed += 1
                    self._cond.notify_all()
                return
            if not future.cancelled():
                # Bypass submit(): pool may be shutting down, but
                # accepted idle work still drains like queued work.
                with self._cond:
                    self._seq += 1
                    self._pending.append(_Job(
                        seq=self._seq, priority=IDLE, key=key,
                        fn=_slice, args=(), kwargs={},
                        future=Future(), enqueued_at=time.monotonic(),
                        label=label or category, category=category, accounted=False))
                    self._cond.notify_all()

        with self._cond:
            self._seq += 1
            self._pending.append(_Job(
                seq=self._seq, priority=IDLE, key=key, fn=_slice,
                args=(), kwargs={}, future=Future(),
                enqueued_at=time.monotonic(),
                label=label or category, category=category, accounted=False))
            self._cond.notify_all()
        return future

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
        if not self.aging_s or job.priority <= INTERACTIVE:
            return float(job.priority)
        waited = max(0.0, now - job.enqueued_at)
        # Aging lifts background at most to just above interactive,
        # and idle at most to background: starved work eventually
        # runs, but never jumps the owner (or, for idle, real work).
        cap = float(BACKGROUND) if job.priority >= IDLE \
            else float(INTERACTIVE) + 0.5
        return max(cap, job.priority - waited / self.aging_s)

    def _purge_cancelled_locked(self) -> None:
        kept = []
        for job in self._pending:
            if job.future.cancelled():
                self._stats.setdefault(
                    job.priority, _LaneStats()).completed += 1
            else:
                kept.append(job)
        self._pending = kept

    def _eligible_locked(self, job: _Job, *, for_dispatch: bool) -> bool:
        if job.key is not None and job.key in self._running_keys:
            return False
        if for_dispatch:
            if self._running >= self.workers:
                # Owner bypass: INTERACTIVE never waits behind
                # non-owner saturation — unless this pool is
                # explicitly serial (workers=1, reserve=0), the
                # department's own invariant.  Owner work already
                # filling the cap still bounds owner concurrency
                # (an owner batch keeps its width; it queues
                # behind owner work, never behind background).
                # Same-key FIFO is checked by the caller's
                # first-for-key scan.
                owner_dispatched = sum(
                    n for prio, n in self._dispatched_by_lane.items()
                    if prio <= INTERACTIVE)
                if not (job.priority <= INTERACTIVE
                        and owner_dispatched < self.workers
                        and not (self.workers == 1
                                 and self.interactive_reserve == 0)):
                    return False
            elif (job.priority >= BACKGROUND
                    and self.interactive_reserve
                    and self._running
                    >= self.workers - self.interactive_reserve):
                return False  # reserve slot stays free for owner
        elif (job.priority >= BACKGROUND and self.interactive_reserve
                and self._running
                >= self.workers - self.interactive_reserve):
            return False
        return True

    def _pick_locked(self, *, for_dispatch: bool) -> _Job | None:
        self._purge_cancelled_locked()
        now = time.monotonic()
        first_for_key: set[str] = set()
        best: _Job | None = None
        best_rank: tuple | None = None
        for job in self._pending:  # submission order = FIFO per key
            if job.key is not None:
                if job.key in first_for_key:
                    continue  # an earlier same-key job goes first
                first_for_key.add(job.key)
            if not self._eligible_locked(job, for_dispatch=for_dispatch):
                continue
            rank = (self._effective(job, now), job.seq)
            if best_rank is None or rank < best_rank:
                best, best_rank = job, rank
        return best

    def _dispatch(self) -> None:
        """Move eligible queued jobs onto the farm (farm backend).

        Triggered on submit and on every completion — no dispatcher
        thread.  Fast path: a full cap with no owner work queued
        costs O(1), so batch submission stays cheap."""
        while True:
            with self._cond:
                if self.backend != "farm" or self._farm is None:
                    self._cond.notify_all()
                    return
                if (self._running >= self.workers
                        and not any(j.priority <= INTERACTIVE
                                    for j in self._pending)):
                    return
                job = self._pick_locked(for_dispatch=True)
                if job is None:
                    return
                self._pending.remove(job)
                job.slot = self._running < self.workers
                if job.slot:
                    self._running += 1
                else:
                    self._owner_running += 1
                self._dispatched_by_lane[job.priority] = \
                    self._dispatched_by_lane.get(job.priority, 0) + 1
                if job.key is not None:
                    self._running_keys.add(job.key)
                farm = self._farm
            # Submit outside the pool lock: farm enqueue is quick,
            # but a dying farm must not wedge pool accounting.
            farm_key = (f"pool{self._uid}:{job.key}"
                        if job.key is not None else None)
            try:
                if job.priority <= INTERACTIVE:
                    farm.submit_owner(
                        self._execute, job, key=farm_key,
                        label=f"dept:{self.department}:{job.label}")
                elif job.priority >= IDLE:
                    farm.submit(
                        self._execute, job, vcore=f"idle:{job.category}",
                        priority=job.priority, key=farm_key,
                        label=job.label or job.category,
                        kind=f"idle:{job.category}", max_pending=0)
                else:
                    farm.submit(
                        self._execute, job, vcore=self.farm_vcore,
                        priority=job.priority, key=farm_key,
                        label=job.label,
                        kind=f"dept:{self.department}", max_pending=0)
            except LaneFull:
                # Farm-side backpressure (should not happen with an
                # unbounded dept core): requeue and retry shortly —
                # accepted work is never dropped.
                with self._cond:
                    if job.slot:
                        self._running -= 1
                    else:
                        self._owner_running -= 1
                    self._dispatched_by_lane[job.priority] = max(
                        0, self._dispatched_by_lane.get(
                            job.priority, 0) - 1)
                    if job.key is not None:
                        self._running_keys.discard(job.key)
                    self._pending.insert(0, job)
                timer = threading.Timer(0.05, self._dispatch)
                timer.daemon = True
                timer.start()
                return
            except Exception as exc:  # noqa: BLE001 - farm died
                self._convert_to_private(
                    f"farm dispatch failed: {type(exc).__name__}: {exc}",
                    [job])
                return

    def _worker(self) -> None:
        """Private-thread backend worker (opt-out / fallback)."""
        while True:
            with self._cond:
                while True:
                    if self._shutdown and not self._pending:
                        return
                    job = self._pick_locked(for_dispatch=False)
                    if job is not None:
                        break
                    self._cond.wait(timeout=0.25)
                self._pending.remove(job)
                job.slot = True
                self._running += 1
                self._dispatched_by_lane[job.priority] = \
                    self._dispatched_by_lane.get(job.priority, 0) + 1
                if job.key is not None:
                    self._running_keys.add(job.key)
            self._execute(job)

    def _execute(self, job: _Job) -> None:
        """Run one dispatched job (farm thread or private thread)."""
        with self._cond:
            job.started = True
            self._executing += 1
            stats = self._stats.setdefault(job.priority, _LaneStats())
            wait = time.monotonic() - job.enqueued_at
            stats.wait_total_s += wait
            stats.wait_max_s = max(stats.wait_max_s, wait)
        if not job.future.set_running_or_notify_cancel():
            self._finish(job, failed=False)
            return
        try:
            result = job.fn(*job.args, **job.kwargs)
        except BaseException as exc:  # isolation: own future only
            if not job.future.done():
                job.future.set_exception(exc)
            self._finish(job, failed=True)
        else:
            if not job.future.done():
                job.future.set_result(result)
            self._finish(job, failed=False)

    def _finish(self, job: _Job, *, failed: bool) -> None:
        with self._cond:
            if job.started:
                self._executing -= 1
            if job.slot:
                self._running -= 1
            else:
                self._owner_running -= 1
            self._dispatched_by_lane[job.priority] = max(
                0, self._dispatched_by_lane.get(job.priority, 0) - 1)
            if job.key is not None:
                self._running_keys.discard(job.key)
            if job.accounted:
                stats = self._stats.setdefault(job.priority, _LaneStats())
                if failed:
                    stats.failed += 1
                else:
                    stats.completed += 1
            backend = self.backend
            self._cond.notify_all()
        if job.accounted:
            _cumulative(
                f"jobs_completed_{'farm' if backend == 'farm' else 'private'}", 1)
        if backend == "farm":
            self._dispatch()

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
                    "running": self._dispatched_by_lane.get(prio, 0),
                    "wait_avg_s": round(
                        s.wait_total_s / s.submitted, 4) if s.submitted else 0.0,
                    "wait_max_s": round(s.wait_max_s, 4),
                }
            farm = self._farm
            return {"workers": self.workers,
                    "interactive_reserve": self.interactive_reserve,
                    "sizing_source": self.sizing_source,
                    "backend": self.backend,
                    "backend_reason": self.backend_reason,
                    "fallback_reason": self.fallback_reason or None,
                    "department": self.department,
                    "farm_vcore": self.farm_vcore
                    if self.backend == "farm" else None,
                    "farm_physical_threads": getattr(
                        farm, "physical_threads", None)
                    if farm is not None else None,
                    "private_threads": sum(
                        1 for t in self._threads if t.is_alive()),
                    "thread_name_prefix": self.thread_name_prefix,
                    "running": self._running + self._owner_running,
                    "cap_slots_used": self._running,
                    "owner_running": self._owner_running,
                    "executing": self._executing,
                    "pending": len(self._pending), "lanes": lanes}

    def shutdown(self, wait: bool = True) -> None:
        with self._cond:
            already = self._shutdown
            self._shutdown = True
            backend = self.backend
            self._cond.notify_all()
        if not already:
            _mark_pool_closed(self._uid)
            if self._shared_lease:
                self._shared_lease = False
                release_shared_farm()
        if backend == "farm":
            # Queued work drains onto the farm; the shared farm
            # itself is never shut down by one department.
            self._dispatch()
            if wait:
                with self._cond:
                    while True:
                        self._purge_cancelled_locked()
                        if not self._pending and not (
                                self._running + self._owner_running):
                            break
                        self._cond.wait(timeout=0.25)
                        # A completion may have converted us to
                        # private; then private threads drain it.
                        if self.backend != "farm":
                            break
                if self.backend != "farm" and wait:
                    for t in list(self._threads):
                        t.join()
            return
        if wait:
            for t in list(self._threads):
                t.join()

    def __enter__(self) -> "PriorityLaneExecutor":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.shutdown()



def _self_proof() -> int:
    """Standalone run: concurrency, per-key order, priority jump."""
    import time as _t
    with PriorityLaneExecutor(workers=4, interactive_reserve=1,
                              department="core") as ex:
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

    ``elastic=True`` (the shared department farm) grows physical
    threads on real demand — a deep queue, or every worker busy
    with work still pending (the nested-submit / cross-department
    blocking shape that deadlocks a fixed shared pool) — up to
    ``max_physical_threads``.  Parked elastic threads cost no CPU;
    utilization accounting integrates capacity over time so growth
    never flatters or hides the busy %.  Fixed-width farms (tiny
    host simulation, proofs) stay exactly fixed.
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
        elastic: bool = False,
        max_physical_threads: int | None = None,
        shrink_idle_s: float = 30.0,
    ) -> None:
        self.physical_threads = max(1, int(physical_threads))
        self.initial_physical_threads = self.physical_threads
        self.elastic = bool(elastic)
        self.max_physical_threads = max(
            self.physical_threads,
            int(max_physical_threads) if max_physical_threads
            else self.physical_threads)
        if not self.elastic:
            self.max_physical_threads = self.physical_threads
        self.thread_name_prefix = thread_name_prefix
        # Elastic threads beyond the initial width exit after this
        # long parked with nothing pending (0 = never shrink), so
        # a burst does not permanently inflate capacity accounting
        # or thread memory.  They regrow on demand.
        self.shrink_idle_s = max(0.0, float(shrink_idle_s))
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
        self._running_workers = 0   # non-owner workers executing
        self._spawned_elastic = 0
        self._last_grow_at = 0.0
        self._grow_timer: threading.Timer | None = None
        # Capacity integral (thread-seconds) for honest busy % when
        # elastic growth changes width mid-window.
        self._capacity_thread_s = 0.0
        self._capacity_last = self._started_at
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
            "elastic_growth": self.elastic,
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
            # Owner overflow: reserved lane busy (or an owner job
            # already queued for it — the enqueue/pick race) + owner
            # submits again -> ephemeral thread now, never a queue
            # behind anything.
            if (priority <= INTERACTIVE and self.owner_overflow
                    and (self._owner_running > 0
                         or any(j.priority <= INTERACTIVE
                                for j in self._pending))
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
            self._maybe_grow_locked()
            return job.future

    # -- elastic growth (shared department farm) ----------------------
    def _capacity_locked(self, now: float) -> float:
        self._capacity_thread_s += \
            (now - self._capacity_last) * self.physical_threads
        self._capacity_last = now
        return self._capacity_thread_s

    def _spawn_workers_locked(self, count: int) -> None:
        self._capacity_locked(time.monotonic())
        for _ in range(count):
            if self.physical_threads >= self.max_physical_threads:
                break
            index = self.physical_threads
            self.physical_threads += 1
            if index >= len(self._worker_busy_s):
                self._worker_busy_s.append(0.0)
                self._worker_jobs.append(0)
            self._spawned_elastic += 1
            thread = threading.Thread(
                target=self._worker, args=(index,), daemon=True,
                name=f"{self.thread_name_prefix}-{index}")
            self._threads.append(thread)
            thread.start()
        self._last_grow_at = time.monotonic()
        self._cond.notify_all()

    def _runnable_pending_locked(self) -> int:
        """Pending real work a new worker could actually run:
        not owner-lane work, not idle, not key-blocked behind a
        running/held key, first job per key only.  Growing for
        key-blocked work would spawn threads that can only park."""
        seen: set[str] = set()
        count = 0
        for job in self._pending:
            if (job.priority <= INTERACTIVE or job.priority >= IDLE
                    or job.future.cancelled()):
                continue
            if job.key is not None:
                if job.key in seen:
                    continue
                seen.add(job.key)
                if (job.key in self._running_keys
                        or job.key in self._held_keys):
                    continue
            count += 1
        return count

    def _maybe_grow_locked(self) -> None:
        """Grow on real demand only: deep queue now, or every
        worker busy with real work still pending (checked again
        after a short timer, so a burst of short jobs does not
        spawn threads it does not need, while blocked/nested work
        — where no completion will ever trigger growth — still
        gets a thread)."""
        if (not self.elastic or self._shutdown
                or self.physical_threads >= self.max_physical_threads):
            return
        pending_real = self._runnable_pending_locked()
        if not pending_real:
            return
        now = time.monotonic()
        if (pending_real >= max(4, self.physical_threads * 2)
                and now - self._last_grow_at >= 0.005):
            self._spawn_workers_locked(min(
                8, max(1, pending_real // 2),
                self.max_physical_threads - self.physical_threads))
            return
        if (self._running_workers >= self.physical_threads
                and self._grow_timer is None):
            timer = threading.Timer(0.01, self._grow_tick)
            timer.daemon = True
            self._grow_timer = timer
            timer.start()

    def _grow_tick(self) -> None:
        with self._cond:
            self._grow_timer = None
            if (self._shutdown or not self.elastic
                    or self.physical_threads
                    >= self.max_physical_threads):
                return
            pending_real = self._runnable_pending_locked()
            if not pending_real:
                return
            if self._running_workers >= self.physical_threads:
                self._spawn_workers_locked(1)
            # Still queued behind busy workers: keep checking —
            # each tick adds at most one thread, so growth tracks
            # sustained demand, not a momentary burst.
            if (self._grow_timer is None
                    and self.physical_threads
                    < self.max_physical_threads):
                timer = threading.Timer(0.01, self._grow_tick)
                timer.daemon = True
                self._grow_timer = timer
                timer.start()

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
        idle_since = time.monotonic()
        while True:
            with self._cond:
                while True:
                    if self._shutdown and not self._pending:
                        return
                    job = self._pick_locked(worker)
                    if job is not None:
                        idle_since = time.monotonic()
                        break
                    if self._shutdown and worker == -1 and not any(
                            j.priority <= INTERACTIVE
                            for j in self._pending):
                        return
                    if (self.elastic and self.shrink_idle_s
                            and worker >= self.initial_physical_threads
                            and worker == self.physical_threads - 1
                            and self.physical_threads
                            > self.initial_physical_threads
                            and not self._pending
                            and time.monotonic() - idle_since
                            >= self.shrink_idle_s):
                        self._capacity_locked(time.monotonic())
                        self.physical_threads -= 1
                        current = threading.current_thread()
                        self._threads = [th for th in self._threads
                                         if th is not current]
                        self._cond.notify_all()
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
                else:
                    self._running_workers += 1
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
                        else:
                            self._running_workers -= 1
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
                self._running_workers -= 1
            if job.key is not None:
                self._running_keys.discard(job.key)
                self._held_keys.discard(job.key)
            self._spawn_owner_overflow_locked()
            self._cond.notify_all()

    def _spawn_owner_overflow_locked(self) -> None:
        """Pending owner work + busy reserved lane -> overflow now.

        Enqueue-time overflow cannot cover jobs dispatched from a
        completion callback while the finishing job's key is still
        held farm-side (department adapter dispatch): those queue
        as pending owner jobs, and without this hook they would
        wait for the reserved thread even though their key just
        freed and overflow capacity exists — serialising owner
        work that should run in parallel."""
        if not self.owner_overflow or self._shutdown:
            return
        if self._owner_running <= 0:
            return  # reserved lane free; its worker picks next
        seen: set[str] = set()
        for job in list(self._pending):
            if job.priority > INTERACTIVE or job.future.cancelled():
                continue
            if job.key is not None:
                if job.key in seen:
                    continue
                seen.add(job.key)
                if (job.key in self._running_keys
                        or job.key in self._held_keys):
                    continue
            self._pending.remove(job)
            core = self._cores[job.vcore]
            if job in core.pending:
                core.pending.remove(job)
            core.running += 1
            self._owner_running += 1
            self._owner_overflow_threads += 1
            if job.key is not None:
                self._running_keys.add(job.key)
            threading.Thread(target=self._run_job, args=(job, -1),
                             daemon=True,
                             name="nm-vfarm-owner-overflow").start()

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
            capacity = max(0.001, self._capacity_locked(now))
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
                "worker_busy_s": [round(v, 4) for v in
                                  self._worker_busy_s[
                                      :self.physical_threads]],
                "worker_jobs": list(
                    self._worker_jobs[:self.physical_threads]),
                "owner_jobs": self._owner_jobs,
                "pending": len(self._pending),
                "pending_real": sum(1 for j in self._pending
                                    if j.priority < IDLE),
                "pending_idle": sum(1 for j in self._pending
                                    if j.priority >= IDLE),
                "steals": self._steals,
                "preemptions": self._preemptions,
                "idle_slices": self._idle_slices,
                "elastic": self.elastic,
                "initial_physical_threads":
                    self.initial_physical_threads,
                "max_physical_threads": self.max_physical_threads,
                "spawned_elastic_threads": self._spawned_elastic,
                "running_workers": self._running_workers,
                "capacity_thread_s": round(capacity, 4),
            }

    def mark_utilization_window(self) -> dict[str, Any]:
        """Return utilization so far and reset the window (before/after)."""
        snap = self.utilization()
        with self._cond:
            now = time.monotonic()
            self._window_start = now
            self._capacity_thread_s = 0.0
            self._capacity_last = now
            self._worker_busy_s = [0.0] * max(
                self.physical_threads, len(self._worker_busy_s))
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
            timer, self._grow_timer = self._grow_timer, None
            self._cond.notify_all()
        if timer is not None:
            timer.cancel()
        if wait:
            for t in [*self._threads, self._owner_thread]:
                t.join(timeout=10)

    def __enter__(self) -> "VirtualCPUFarm":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.shutdown()


# ── Shared department farm + pool registry (wave 16) ─────────────────
# One process-wide VirtualCPUFarm that every department pool rides
# by default.  Before wave 16 each of the 132 PriorityLaneExecutor
# sites spawned its own private threads and the farm sat idle
# between chat turns; now department work itself feeds the virtual
# cores, idle slices fill with labelled idle work, and the
# dashboard (department_pool_stats) shows migrated vs private vs
# fallback pools with honest thread accounting.  The shared farm
# is elastic: initial width from the runtime sizing envelope,
# growing on sustained real demand up to NM_FARM_MAX_THREADS so
# migrating departments never designs concurrency down — a small
# host gets the same departments, lanes and ordering, scheduled
# onto fewer threads, with borrowing as the CPU escape hatch.

_SHARED_FARM: VirtualCPUFarm | None = None
_SHARED_LOCK = threading.Lock()
_SHARED_LEASES = 0
_REGISTRY_LOCK = threading.Lock()
_POOL_REGISTRY: dict[int, dict[str, Any]] = {}
_CUMULATIVE: dict[str, int] = {}


def _cumulative(key: str, delta: int) -> None:
    with _REGISTRY_LOCK:
        _CUMULATIVE[key] = _CUMULATIVE.get(key, 0) + delta


def get_shared_farm(physical_threads: int | None = None,
                    max_physical_threads: int | None = None,
                    ) -> VirtualCPUFarm:
    """The process-wide department farm, created on first use.

    Width: ``NM_FARM_THREADS`` pin, else the larger of the
    caller's hint and the runtime sizing envelope's lane width
    (capped at 64 initial threads).  Elastic ceiling:
    ``NM_FARM_MAX_THREADS``, else ``max_physical_threads``, else
    ``min(256, max(64, cpu*32))`` — IO concurrency departments
    had from private pools is preserved by growth, not capped
    by the initial width.  Each call takes a lease; the farm
    stays warm at zero leases (parked threads cost no CPU) until
    :func:`shutdown_shared_farm`."""
    global _SHARED_FARM, _SHARED_LEASES
    with _SHARED_LOCK:
        farm = _SHARED_FARM
        if farm is not None and not farm._shutdown:
            _SHARED_LEASES += 1
            return farm
        env_width = os.environ.get("NM_FARM_THREADS", "").strip()
        if env_width:
            try:
                width = max(1, int(env_width))
            except ValueError:
                width = 0
        else:
            width = 0
        if not width:
            # Initial width is a starting point, not a cap: elastic
            # growth + shrink track real demand, so start near CPU
            # width instead of the per-pool lane width (which would
            # park a dozen threads and dilute utilization).
            width = max(2, min(default_workers(), 32,
                               max(4, (os.cpu_count() or 4) * 2),
                               int(physical_threads or 32)))
        env_max = os.environ.get("NM_FARM_MAX_THREADS", "").strip()
        if env_max:
            try:
                ceiling = max(width, int(env_max))
            except ValueError:
                ceiling = width
        elif max_physical_threads:
            ceiling = max(width, int(max_physical_threads))
        else:
            ceiling = max(width, min(256, max(
                64, (os.cpu_count() or 4) * 32)))
        farm = VirtualCPUFarm(
            physical_threads=width, elastic=ceiling > width,
            max_physical_threads=ceiling,
            thread_name_prefix="nm-farm")
        _SHARED_FARM = farm
        _SHARED_LEASES += 1
        return farm


def peek_shared_farm() -> VirtualCPUFarm | None:
    """Existing shared farm or None — never creates one (dashboard)."""
    with _SHARED_LOCK:
        farm = _SHARED_FARM
        return farm if farm is not None and not farm._shutdown else None


def release_shared_farm() -> None:
    """Drop one lease.  The farm stays warm for the next pool."""
    global _SHARED_LEASES
    with _SHARED_LOCK:
        _SHARED_LEASES = max(0, _SHARED_LEASES - 1)


def shutdown_shared_farm(wait: bool = True) -> bool:
    """Shut the shared farm down (tests, process teardown).

    Live farm-backed pools fall back to private threads on their
    next dispatch — accepted work is never lost.  Returns True
    when a farm was actually shut down."""
    global _SHARED_FARM, _SHARED_LEASES
    with _SHARED_LOCK:
        farm, _SHARED_FARM = _SHARED_FARM, None
        _SHARED_LEASES = 0
    if farm is None:
        return False
    farm.shutdown(wait=wait)
    return True


def _recompute_dept_weight(department: str) -> None:
    """Stride weight for a department core = summed concurrency
    cap of its active farm pools (clamped), preserving the
    relative throughput private pools had when the farm is
    saturated.  Fairness is per department, not per pool."""
    farm = peek_shared_farm()
    if farm is None:
        return
    with _REGISTRY_LOCK:
        cap = sum(rec["workers"] for rec in _POOL_REGISTRY.values()
                  if rec["department"] == department
                  and not rec["closed"] and rec["backend"] == "farm")
    try:
        core = farm.core(f"dept:{department}", max_pending=0)
        core.weight = float(max(1, min(cap, 64)))
    except Exception:  # noqa: BLE001 - weighting never breaks pools
        pass


def _register_pool(pool: PriorityLaneExecutor) -> None:
    record = {
        "uid": pool._uid, "department": pool.department,
        "backend": pool.backend, "workers": pool.workers,
        "interactive_reserve": pool.interactive_reserve,
        "thread_name_prefix": pool.thread_name_prefix,
        "created_at": time.time(), "closed": False,
        "ref": weakref.ref(pool, lambda _r, uid=pool._uid:
                           _mark_pool_closed(uid)),
    }
    with _REGISTRY_LOCK:
        _POOL_REGISTRY[pool._uid] = record
        # Prune old closed records; cumulative counters keep totals.
        closed = [uid for uid, rec in _POOL_REGISTRY.items()
                  if rec["closed"]]
        for uid in closed[:-1024] if len(closed) > 1024 else []:
            del _POOL_REGISTRY[uid]
        key = {"farm": "pools_created_farm",
               "private": "pools_created_private"}.get(
                   pool.backend, "pools_created_fallback")
        _CUMULATIVE[key] = _CUMULATIVE.get(key, 0) + 1
        if pool.backend == "farm":
            _CUMULATIVE["private_threads_avoided_cumulative"] = \
                _CUMULATIVE.get("private_threads_avoided_cumulative", 0) \
                + pool.workers
    if pool.backend == "farm":
        _recompute_dept_weight(pool.department)


def _mark_pool_closed(uid: int) -> None:
    with _REGISTRY_LOCK:
        record = _POOL_REGISTRY.get(uid)
        if record is None or record["closed"]:
            return
        record["closed"] = True
        department = record["department"]
    _recompute_dept_weight(department)


def department_pool_stats() -> dict[str, Any]:
    """Utilization-dashboard data for department pool migration.

    Active pools by backend, per-department caps/queues, honest
    thread accounting (private threads avoided by active farm
    pools minus the shared farm's actual threads), cumulative
    migration counters, and the shared farm's utilization when it
    exists.  Never creates the farm just to report on it."""
    with _REGISTRY_LOCK:
        records = [dict(rec) for rec in _POOL_REGISTRY.values()]
        cumulative = dict(_CUMULATIVE)
    active = [rec for rec in records if not rec["closed"]]
    departments: dict[str, dict[str, Any]] = {}
    for rec in active:
        dept = departments.setdefault(rec["department"], {
            "active_pools": 0, "farm_pools": 0, "private_pools": 0,
            "fallback_pools": 0, "workers_cap": 0, "pending": 0,
            "running": 0, "submitted": 0, "completed": 0,
            "failed": 0})
        dept["active_pools"] += 1
        dept[{"farm": "farm_pools", "private": "private_pools"}.get(
            rec["backend"], "fallback_pools")] += 1
        dept["workers_cap"] += rec["workers"]
        pool = rec["ref"]()
        if pool is not None:
            try:
                st = pool.stats()
            except Exception:  # noqa: BLE001 - dashboard never breaks
                continue
            # Backend can convert farm -> fallback mid-life.
            if st["backend"] != rec["backend"]:
                dept[{"farm": "farm_pools",
                      "private": "private_pools"}.get(
                          rec["backend"], "fallback_pools")] -= 1
                dept[{"farm": "farm_pools",
                      "private": "private_pools"}.get(
                          st["backend"], "fallback_pools")] += 1
            dept["pending"] += st["pending"]
            dept["running"] += st["running"]
            for lane in st["lanes"].values():
                dept["submitted"] += lane["submitted"]
                dept["completed"] += lane["completed"]
                dept["failed"] += lane["failed"]
    farm_pools = sum(d["farm_pools"] for d in departments.values())
    private_pools = sum(d["private_pools"]
                        for d in departments.values())
    fallback_pools = sum(d["fallback_pools"]
                         for d in departments.values())
    avoided = sum(rec["workers"] for rec in active
                  if rec["backend"] == "farm")
    farm = peek_shared_farm()
    farm_threads = 0
    utilization = None
    if farm is not None:
        util = farm.utilization()
        utilization = util
        farm_threads = (util["physical_threads"]
                        + util["owner_reserved_threads"]
                        + util["owner_overflow_threads"])
    with _SHARED_LOCK:
        leases = _SHARED_LEASES
    return {
        "active_pools": len(active),
        "active_farm_pools": farm_pools,
        "active_private_pools": private_pools,
        "active_fallback_pools": fallback_pools,
        "active_departments": len(departments),
        "departments": dict(sorted(departments.items())),
        "private_threads_avoided_active": avoided,
        "shared_farm_threads": farm_threads,
        "net_threads_saved_active": avoided - farm_threads,
        "shared_farm_leases": leases,
        "shared_farm_utilization": utilization,
        "env_mode": os.environ.get("NM_DEPT_FARM", "") or "default-farm",
        "cumulative": cumulative,
    }


if __name__ == "__main__":
    raise SystemExit(_self_proof())
