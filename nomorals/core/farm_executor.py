"""FarmThreadPoolExecutor: the ThreadPoolExecutor on-ramp to the farm.

Wave 17.  The tree constructed ~190 raw
:class:`concurrent.futures.ThreadPoolExecutor` pools, each spawning
private threads that bypassed the shared :class:`VirtualCPUFarm` —
the farm sat idle between chat turns while departments fragmented
across hundreds of parked threads.  This module is the drop-in
replacement: same constructor (``max_workers`` /
``thread_name_prefix`` / ``initializer`` / ``initargs``), same
``submit`` / ``map`` / ``shutdown(wait, cancel_futures)`` / context
manager surface, but execution rides the shared farm's department
virtual core (``dept:<department>``, derived from the thread-name
prefix or the calling module) instead of private threads.

Semantics, honestly:

* ``max_workers`` is a real concurrency cap enforced by this
  adapter's queue before dispatch — ``None`` takes the stdlib
  default ``min(32, cpu + 4)``, ``0``/negative raises
  ``ValueError`` exactly like the stdlib.  A serial pool
  (``max_workers=1``) stays serial.
* Nested submission cannot deadlock the way a fixed private pool
  does: a job that submits to a saturated farm pool (its own or
  another) gets an elastic overflow slot (counted in stats as
  ``nested_overflow``) and the elastic farm grows a physical
  thread for it; ``Future.result()`` called from inside a pool job
  additionally *helps* by running queued work on the waiting
  thread.  The cap therefore bounds external concurrency; nested
  work is elastic rather than deadlocked.
* Owner/interactive naming routes to the farm's reserved owner
  lane: a prefix containing ``owner`` or ``interactive`` (the
  existing ``partner-owner`` / ``devon-browser-owner`` shape) never
  queues behind saturated background farm work.  ``background`` in
  the prefix takes the background band.  The executing thread is
  renamed to ``<prefix>_<n>`` for the job's duration, like stdlib
  worker names.
* ``initializer`` runs once per (physical thread, pool) before
  that pool's first job on the thread — farm threads are shared,
  so initializer thread-locals can outlive the pool on that
  thread.  Pools whose correctness depends on a *dedicated*
  thread (Playwright launch lanes, the SQLite asyncdb
  thread-local connection) must stay private; they are the
  audited exceptions, not migrated.  An initializer failure
  breaks the pool (``BrokenThreadPool``), like stdlib.
* Opt-out is owner sovereignty, never a cage: ``farm=False``,
  ``NM_THREADPOOL_FARM=off`` (or the wave-16 ``NM_DEPT_FARM=off``
  kill switch), ``NM_THREADPOOL_FARM_ONLY=`` /
  ``NM_THREADPOOL_FARM_EXCLUDE=`` department lists.  Private
  fallback is honest: if the farm cannot be built or dies under a
  live pool, the pool converts to real private threads, says so
  in :meth:`FarmThreadPoolExecutor.stats`
  (``backend="private-fallback"`` + reason), and loses no
  accepted work.  ``shutdown()`` never shuts down the shared farm.

Standalone: ``python -m nomorals.core.farm_executor`` runs a
self-proof (cap, nested submit, owner lane) and prints stats.
"""
from __future__ import annotations

import concurrent.futures as cf
import os
import sys
import threading
import time
import weakref
from concurrent.futures import Executor, Future
from concurrent.futures.thread import BrokenThreadPool
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Iterator

from .lanes import (BACKGROUND, INTERACTIVE, ROUTE_FARM_LANE,
                    ROUTE_IO_LANE, STANDARD, VirtualCPUFarm,
                    _resolve_classification, classify_work,
                    get_shared_farm, host_cpu_capacity,
                    release_shared_farm, route_declared_work,
                    work_routing_stats)

__all__ = ["FarmThreadPoolExecutor", "farm_thread_pool_stats",
           "thread_pool_farm_mode"]

_tls = threading.local()
_REGISTRY_LOCK = threading.Lock()
_POOL_REGISTRY: dict[int, dict[str, Any]] = {}
_CUMULATIVE: dict[str, int] = {}
_UID_LOCK = threading.Lock()
_UID = 0


def _next_uid() -> int:
    global _UID
    with _UID_LOCK:
        _UID += 1
        return _UID


def _cumulative(key: str, delta: int = 1) -> None:
    with _REGISTRY_LOCK:
        _CUMULATIVE[key] = _CUMULATIVE.get(key, 0) + delta


def _env_list(name: str) -> set[str]:
    return {part.strip().lower() for part in
            os.environ.get(name, "").split(",") if part.strip()}


def thread_pool_farm_mode(department: str = "") -> tuple[bool, str]:
    """Auto-mode farm decision for one thread pool (owner sovereignty).

    Default: farm.  ``NM_THREADPOOL_FARM=off`` flips every migrated
    pool back to private threads; the wave-16 ``NM_DEPT_FARM=off``
    kill switch is honoured too (one switch cages nothing, it
    *uncages* everything).  ``NM_THREADPOOL_FARM_ONLY=`` restricts
    migration to named departments; ``NM_THREADPOOL_FARM_EXCLUDE=``
    exempts named departments.  An explicit ``farm=`` constructor
    argument beats all of these."""
    dept = str(department or "").strip().lower()
    for env in ("NM_THREADPOOL_FARM", "NM_DEPT_FARM"):
        mode = os.environ.get(env, "").strip().lower()
        if mode in ("0", "off", "no", "false", "private", "none"):
            return False, f"{env}=off (owner kill switch)"
    only = _env_list("NM_THREADPOOL_FARM_ONLY")
    if only and dept not in only:
        return False, "not in NM_THREADPOOL_FARM_ONLY opt-in list"
    if dept and dept in _env_list("NM_THREADPOOL_FARM_EXCLUDE"):
        return False, "in NM_THREADPOOL_FARM_EXCLUDE opt-out list"
    return True, "shared farm (default)"


def _derive_department(explicit: str, thread_name_prefix: str) -> str:
    """Department identity for the virtual core / opt-out lists.

    Explicit ``department=`` wins; else the thread-name prefix
    (``nm-accounts-batch`` -> ``accounts``); else the calling
    module (``nomorals.finance.department`` -> ``finance``), so
    migrated construction sites get a stable identity with no
    call-site edits."""
    if explicit:
        return str(explicit).strip().lower()
    prefix = str(thread_name_prefix or "").strip().lower()
    if prefix and not prefix.startswith("threadpoolexecutor"):
        name = prefix[3:] if prefix.startswith("nm-") else prefix
        for suffix in ("-department", "-dept", "-lane", "-owner",
                       "-batch", "-qa", "-pool", "-workers",
                       "-worker", "-executor"):
            if name.endswith(suffix) and len(name) > len(suffix):
                name = name[: -len(suffix)]
                break
        if name:
            return name
    frame = sys._getframe(1)
    try:
        while frame is not None:
            module = str(frame.f_globals.get("__name__", ""))
            if module not in (__name__, "nomorals.core.lanes"):
                parts = module.split(".")
                if parts[0] == "nomorals" and len(parts) > 1:
                    return parts[1]
                return parts[-1] or "default"
            frame = frame.f_back
    finally:
        del frame
    return "default"


def _derive_priority(thread_name_prefix: str,
                     explicit: int | None) -> int:
    if explicit is not None:
        return int(explicit)
    prefix = str(thread_name_prefix or "").lower()
    if "owner" in prefix or "interactive" in prefix:
        return INTERACTIVE
    if "background" in prefix:
        return BACKGROUND
    return STANDARD


@dataclass
class _PoolJob:
    seq: int
    fn: Callable[..., Any]
    args: tuple
    kwargs: dict
    future: "_HelpingFuture"
    enqueued_at: float
    overflow: bool = False     # nested-submit elastic slot (past cap)
    dispatched: bool = False   # handed to farm / private pool
    started: bool = False
    work_kind: str = "unknown"  # io|cpu|blocking_native|unknown
    work_routes: bool = False   # declared cpu/blocking -> off-lane routing
    timeout_s: float = 30.0


class _HelpingFuture(Future):
    """Future whose ``result()`` helps drain queued pool work when
    called from inside a pool job — the waiting thread runs queued
    jobs instead of parking while the work it waits for sits
    cap-blocked behind it (nested-submit deadlock freedom on even
    a fixed-width farm).  External callers get plain Future
    behaviour; thread identity is never hijacked for them."""

    _pool: "FarmThreadPoolExecutor | None" = None

    def result(self, timeout: float | None = None) -> Any:
        if self.done() or not getattr(_tls, "stack", None):
            return super().result(timeout=timeout)
        deadline = (None if timeout is None
                    else time.monotonic() + timeout)
        while not self.done():
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise cf.TimeoutError()
            else:
                remaining = None
            helped = False
            pool = self._pool
            if pool is not None:
                helped = pool._help_once()
            if not helped:
                # Nothing claimable (target already dispatched to
                # the farm, or another pool's queue): wait briefly,
                # then re-check for claimable work.
                wait_s = 0.01 if remaining is None else min(0.01,
                                                             remaining)
                try:
                    return super().result(timeout=wait_s)
                except cf.TimeoutError:
                    continue
        return super().result(timeout=0)


class FarmThreadPoolExecutor(Executor):
    """``concurrent.futures.Executor`` drop-in riding the farm.

    Extra keyword-only seams beyond the stdlib signature:
    ``department=`` (virtual-core identity), ``priority=`` (lane
    override; default derived from the prefix), ``farm=``
    (``False`` private opt-out, ``True`` force shared farm, or an
    injected :class:`VirtualCPUFarm`), ``farm_factory=``
    (construction seam; a raising factory exercises the honest
    private fallback)."""

    def __init__(
        self,
        max_workers: int | None = None,
        thread_name_prefix: str = "",
        initializer: Callable[..., Any] | None = None,
        initargs: tuple = (),
        *,
        department: str = "",
        priority: int | None = None,
        farm: Any = None,
        farm_factory: Callable[..., Any] | None = None,
        work_kind: str = "",
        timeout_s: float = 30.0,
    ) -> None:
        if max_workers is None:
            max_workers = min(32, (os.cpu_count() or 1) + 4)
        if int(max_workers) <= 0:
            raise ValueError("max_workers must be greater than 0")
        self._max_workers = int(max_workers)
        self.max_workers = self._max_workers
        self._uid = _next_uid()
        self._thread_name_prefix = (
            str(thread_name_prefix)
            or f"ThreadPoolExecutor-{self._uid}")
        self.thread_name_prefix = self._thread_name_prefix
        self._initializer = initializer
        self._initargs = tuple(initargs)
        self.department = _derive_department(
            department, thread_name_prefix)
        self.priority = _derive_priority(thread_name_prefix, priority)
        # Pool-level work declaration: cpu pools route native/
        # mesh/process, blocking pools to capped sacrificial
        # processes, io pools stay on lanes.  Per-job override via
        # submit_kind(); callable declarations beat the pool.
        # Heuristics only label.
        self._pool_classification = classify_work(explicit=work_kind) \
            if work_kind else classify_work()
        if work_kind:
            self._pool_classification["source"] = "pool"
        self.work_kind = self._pool_classification["kind"]
        if float(timeout_s) <= 0:
            raise ValueError("timeout_s must be > 0")
        if initializer is not None and \
                self._pool_classification["off_lane"]:
            # Initializer thread-locals do not exist in a process
            # worker; silently routing would break correctness.
            raise ValueError(
                "initializer + declared cpu/blocking pool conflict: "
                "initializer state cannot cross the process "
                "boundary; declare io/unknown or drop initializer")
        self._timeout_s = float(timeout_s)
        self._work_kind_counts: dict[str, int] = {}
        self._route_counts: dict[str, int] = {}
        self._kind_route_counts: dict[str, int] = {}
        self._cond = threading.Condition()
        self._queue: list[_PoolJob] = []
        self._running = 0          # cap slots dispatched/running
        self._overflow_running = 0
        self._executing = 0
        self._seq = 0
        self._shutdown = False
        self._broken: str = ""
        self._stats = {"submitted": 0, "completed": 0, "failed": 0,
                       "cancelled": 0, "nested_overflow": 0,
                       "helped": 0, "wait_total_s": 0.0,
                       "wait_max_s": 0.0}
        self._farm: VirtualCPUFarm | None = None
        self._shared_lease = False
        self._private: cf.ThreadPoolExecutor | None = None
        self.fallback_reason = ""
        self.backend_reason = ""
        if farm is False:
            self.backend = "private"
            self.backend_reason = "farm=False (pool opt-out)"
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
                if farm is True else thread_pool_farm_mode(
                    self.department)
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
            self._start_private()
        _register_pool(self)

    # -- backend helpers ----------------------------------------------
    @property
    def using_farm(self) -> bool:
        return self.backend == "farm" and self._farm is not None

    @property
    def farm_vcore(self) -> str:
        return f"dept:{self.department}"

    @property
    def _threads(self) -> list[threading.Thread]:
        """Stdlib-shaped introspection, honest: farm pools own no
        threads; private pools report their real workers."""
        if self._private is not None:
            return list(self._private._threads)  # noqa: SLF001
        return []

    def _start_private(self) -> None:
        self._private = cf.ThreadPoolExecutor(
            max_workers=self._max_workers,
            thread_name_prefix=self._thread_name_prefix)

    def _convert_to_private(self, reason: str) -> None:
        """Farm died under a live pool: private threads take over.

        Queued (never dispatched) jobs dispatch privately; jobs the
        farm already accepted finish there and their completion
        drives further private dispatch.  Accepted work is never
        lost and farm semantics are never faked after conversion."""
        with self._cond:
            if self.backend != "farm":
                return
            self.backend = "private-fallback"
            self.fallback_reason = reason
            _cumulative("fallback_conversions")
            if self._shared_lease:
                self._shared_lease = False
                release_shared_farm()
            self._farm = None
            self._start_private()
            self._cond.notify_all()
        self._dispatch()

    # -- submission ----------------------------------------------------
    def submit(self, fn: Callable[..., Any], /, *args: Any,
               **kwargs: Any) -> Future:
        return self._submit(fn, args, kwargs, work_kind="",
                            timeout_s=None)

    def submit_kind(self, fn: Callable[..., Any], /, *args: Any,
                    work_kind: str = "", timeout_s: float | None = None,
                    **kwargs: Any) -> Future:
        """Submit with an explicit work class (io/cpu/blocking_native).

        Stdlib ``submit`` keeps its exact signature (kwargs belong to
        ``fn``), so per-job classification gets its own verb."""
        return self._submit(fn, args, kwargs, work_kind=work_kind,
                            timeout_s=timeout_s)

    def _submit(self, fn: Callable[..., Any], args: tuple,
                kwargs: dict, *, work_kind: str,
                timeout_s: float | None) -> Future:
        classification = _resolve_classification(
            fn, work_kind, "", self._pool_classification)
        with self._cond:
            if self._broken:
                raise BrokenThreadPool(
                    f"initializer failed: {self._broken}")
            if self._shutdown:
                raise RuntimeError(
                    "cannot schedule new futures after shutdown")
            self._seq += 1
            # Nested submit into a saturated pool: elastic overflow
            # slot instead of the stdlib fixed-pool deadlock.  The
            # cap still bounds external concurrency.
            nested = bool(getattr(_tls, "stack", None))
            overflow = nested and self._running >= self._max_workers
            job = _PoolJob(seq=self._seq, fn=fn, args=args,
                           kwargs=kwargs, future=_HelpingFuture(),
                           enqueued_at=time.monotonic(),
                           overflow=overflow,
                           work_kind=classification["kind"],
                           work_routes=bool(classification["off_lane"]),
                           timeout_s=(self._timeout_s
                                      if timeout_s is None
                                      else float(timeout_s)))
            self._work_kind_counts[classification["kind"]] = \
                self._work_kind_counts.get(classification["kind"], 0) + 1
            job.future._pool = self
            self._queue.append(job)
            self._stats["submitted"] += 1
            if overflow:
                self._stats["nested_overflow"] += 1
                _cumulative("nested_overflow")
        _cumulative(f"jobs_submitted_"
                    f"{'farm' if self.backend == 'farm' else 'private'}")
        self._dispatch()
        return job.future

    def map(self, fn: Callable[..., Any], *iterables: Iterable[Any],
            timeout: float | None = None,
            chunksize: int = 1, work_kind: str = "",
            timeout_s: float | None = None) -> Iterator[Any]:
        """Stdlib ``Executor.map`` shape (chunksize accepted and
        ignored, as ThreadPoolExecutor does).  Results in input
        order; ``timeout`` bounds the whole map.  ``work_kind=``
        declares the batch's physics (extra kw beyond stdlib)."""
        if timeout is not None:
            end_time = timeout + time.monotonic()
        futures = [self.submit_kind(fn, *args, work_kind=work_kind,
                                     timeout_s=timeout_s)
                   for args in zip(*iterables)]

        def result_iterator() -> Iterator[Any]:
            try:
                for future in futures:
                    if timeout is None:
                        yield future.result()
                    else:
                        yield future.result(
                            end_time - time.monotonic())
            finally:
                for future in futures:
                    future.cancel()

        return result_iterator()

    # -- scheduling ------------------------------------------------------
    def _dispatch(self) -> None:
        """Move eligible queued jobs to the farm / private pool.

        Triggered on submit and on every completion — no dispatcher
        thread.  Cap slots gate dispatch; overflow (nested) jobs
        dispatch past the cap."""
        while True:
            with self._cond:
                job = None
                for candidate in self._queue:
                    if candidate.future.cancelled():
                        continue
                    if (candidate.overflow
                            or self._running < self._max_workers):
                        job = candidate
                        break
                # Purge cancelled queue entries while we scan.
                kept = []
                for queued in self._queue:
                    if queued.future.cancelled() and queued is not job:
                        self._stats["cancelled"] += 1
                    else:
                        kept.append(queued)
                self._queue = kept
                if job is None:
                    self._cond.notify_all()
                    return
                self._queue.remove(job)
                job.dispatched = True
                if job.overflow:
                    self._overflow_running += 1
                else:
                    self._running += 1
                backend = self.backend
                farm = self._farm
                private = self._private
            # Submit outside the pool lock: a dying farm must not
            # wedge pool accounting.
            try:
                if backend == "farm" and farm is not None:
                    label = (f"tpool:{self.department}:"
                             f"{getattr(job.fn, '__name__', 'job')}")
                    if self.priority <= INTERACTIVE:
                        farm.submit_owner(self._execute, job,
                                          label=label)
                    else:
                        farm.submit(
                            self._execute, job,
                            vcore=self.farm_vcore,
                            priority=self.priority, label=label,
                            kind=f"tpool:{self.department}",
                            max_pending=0)
                elif private is not None:
                    private.submit(self._execute, job)
                else:  # pragma: no cover - backend always set
                    raise RuntimeError("no backend available")
            except Exception as exc:  # noqa: BLE001 - farm died
                with self._cond:
                    if job.overflow:
                        self._overflow_running -= 1
                    else:
                        self._running -= 1
                    job.dispatched = False
                    self._queue.insert(0, job)
                if backend == "farm":
                    self._convert_to_private(
                        f"farm dispatch failed: "
                        f"{type(exc).__name__}: {exc}")
                else:
                    # Private pool itself refused (shutdown race):
                    # fail the job honestly instead of spinning.
                    with self._cond:
                        if job in self._queue:
                            self._queue.remove(job)
                    if not job.future.done():
                        job.future.set_exception(exc)
                return

    def _help_once(self) -> bool:
        """Run one queued job on the calling (waiting) thread.

        Only queued, never-dispatched jobs are claimable; the
        helper thread is already inside a pool job, so executing
        here adds no thread and cannot deadlock on the cap."""
        with self._cond:
            job = None
            for candidate in self._queue:
                if not candidate.future.cancelled():
                    job = candidate
                    break
            if job is None:
                return False
            self._queue.remove(job)
            job.dispatched = True
            job.overflow = True
            self._overflow_running += 1
            self._stats["helped"] += 1
            _cumulative("helped_jobs")
        self._execute(job)
        return True

    def _record_route(self, kind: str, route: str) -> None:
        with self._cond:
            self._route_counts[route] = \
                self._route_counts.get(route, 0) + 1
            key = f"{kind}:{route}"
            self._kind_route_counts[key] = \
                self._kind_route_counts.get(key, 0) + 1

    def _execute(self, job: _PoolJob) -> None:
        with self._cond:
            job.started = True
            self._executing += 1
            wait = time.monotonic() - job.enqueued_at
            self._stats["wait_total_s"] += wait
            self._stats["wait_max_s"] = max(
                self._stats["wait_max_s"], wait)
        if not job.future.set_running_or_notify_cancel():
            self._finish(job, failed=False, cancelled=True)
            return
        thread = threading.current_thread()
        old_name = thread.name
        thread.name = f"{self._thread_name_prefix}_{job.seq}"
        stack = getattr(_tls, "stack", None)
        if stack is None:
            stack = _tls.stack = []
        stack.append(self._uid)
        try:
            if self._initializer is not None:
                initialized = getattr(_tls, "initialized", None)
                if initialized is None:
                    initialized = _tls.initialized = set()
                if self._uid not in initialized:
                    self._initializer(*self._initargs)
                    initialized.add(self._uid)
        except BaseException as exc:  # noqa: BLE001 - broken pool
            stack.pop()
            thread.name = old_name
            self._break_pool(exc)
            if not job.future.done():
                job.future.set_exception(BrokenThreadPool(
                    f"initializer failed: "
                    f"{type(exc).__name__}: {exc}"))
            self._finish(job, failed=True)
            return
        try:
            if job.work_routes and self._initializer is not None:
                raise ValueError(
                    "initializer + declared cpu/blocking job "
                    "conflict: initializer state cannot cross the "
                    "process boundary")
            if job.work_routes:
                routed, route = route_declared_work(
                    job.fn, job.args, job.kwargs, kind=job.work_kind,
                    priority=self.priority,
                    timeout_s=job.timeout_s,
                    label=f"tpool:{self.department}")
                assert routed is not None
                self._record_route(job.work_kind, route)
                result = routed.result()
            else:
                route = ROUTE_IO_LANE if job.work_kind == "io" \
                    else ROUTE_FARM_LANE
                self._record_route(job.work_kind, route)
                result = job.fn(*job.args, **job.kwargs)
        except BaseException as exc:  # noqa: BLE001 - own future only
            if not job.future.done():
                job.future.set_exception(exc)
            self._finish(job, failed=True)
        else:
            if not job.future.done():
                job.future.set_result(result)
            self._finish(job, failed=False)
        finally:
            stack.pop()
            thread.name = old_name

    def _break_pool(self, exc: BaseException) -> None:
        with self._cond:
            if not self._broken:
                self._broken = f"{type(exc).__name__}: {exc}"
                queued, self._queue = self._queue, []
            else:
                queued = []
            self._cond.notify_all()
        for job in queued:
            if not job.future.done():
                job.future.set_exception(BrokenThreadPool(
                    f"initializer failed: {self._broken}"))

    def _finish(self, job: _PoolJob, *, failed: bool,
                cancelled: bool = False) -> None:
        with self._cond:
            if job.started:
                self._executing -= 1
            if job.overflow:
                self._overflow_running -= 1
            else:
                self._running -= 1
            if cancelled:
                self._stats["cancelled"] += 1
            elif failed:
                self._stats["failed"] += 1
            else:
                self._stats["completed"] += 1
            backend = self.backend
            self._cond.notify_all()
        _cumulative(f"jobs_completed_"
                    f"{'farm' if backend == 'farm' else 'private'}")
        self._dispatch()
        self._maybe_shutdown_private()

    def _maybe_shutdown_private(self) -> None:
        """Private backend: shut the real pool down only once our
        queue has fully drained into it — ``shutdown(wait=False)``
        must still run queued futures (stdlib semantics), and
        dispatching into an already-shut private pool would fail
        accepted work."""
        with self._cond:
            if (not self._shutdown or self.backend == "farm"
                    or self._private is None or self._queue
                    or self._running + self._overflow_running):
                return
            private, self._private = self._private, None
        private.shutdown(wait=False)

    # -- introspection / lifecycle --------------------------------------
    def stats(self) -> dict[str, Any]:
        with self._cond:
            submitted = self._stats["submitted"]
            return {
                "max_workers": self._max_workers,
                "backend": self.backend,
                "backend_reason": self.backend_reason,
                "fallback_reason": self.fallback_reason or None,
                "department": self.department,
                "farm_vcore": (self.farm_vcore
                               if self.backend == "farm" else None),
                "priority": self.priority,
                "thread_name_prefix": self._thread_name_prefix,
                "private_threads": len(self._threads),
                "running": self._running + self._overflow_running,
                "cap_slots_used": self._running,
                "overflow_running": self._overflow_running,
                "executing": self._executing,
                "pending": len(self._queue),
                "submitted": submitted,
                "completed": self._stats["completed"],
                "failed": self._stats["failed"],
                "cancelled": self._stats["cancelled"],
                "nested_overflow": self._stats["nested_overflow"],
                "helped": self._stats["helped"],
                "wait_avg_s": round(
                    self._stats["wait_total_s"] / submitted, 4)
                if submitted else 0.0,
                "wait_max_s": round(self._stats["wait_max_s"], 4),
                "shutdown": self._shutdown,
                "broken": self._broken or None,
                "work_kind": self.work_kind,
                "work_kind_counts": dict(self._work_kind_counts),
                "route_counts": dict(self._route_counts),
                "actual_route_counts": dict(self._route_counts),
                "kind_route_counts": dict(self._kind_route_counts),
                "work_routing": work_routing_stats(),
            }

    def shutdown(self, wait: bool = True,
                 *, cancel_futures: bool = False) -> None:
        with self._cond:
            already = self._shutdown
            self._shutdown = True
            queued = list(self._queue) if cancel_futures else []
            if cancel_futures:
                self._queue = []
            backend = self.backend
            private = self._private
            self._cond.notify_all()
        for job in queued:
            if job.future.cancel():
                with self._cond:
                    self._stats["cancelled"] += 1
        if not already:
            _mark_pool_closed(self._uid)
            if self._shared_lease:
                self._shared_lease = False
                release_shared_farm()
        if backend != "farm":
            # Queued work drains through dispatch into the private
            # pool; the private pool itself shuts down once drained
            # (immediately when wait=True, via _finish otherwise).
            self._dispatch()
            if wait:
                with self._cond:
                    while self._queue or (
                            self._running + self._overflow_running):
                        self._queue = [j for j in self._queue
                                       if not j.future.cancelled()]
                        if not self._queue and not (
                                self._running
                                + self._overflow_running):
                            break
                        self._cond.wait(timeout=0.25)
                self._maybe_shutdown_private()
            else:
                self._maybe_shutdown_private()
            return
        # Farm backend: queued work drains onto the farm; the
        # shared farm itself is never shut down by one pool.
        self._dispatch()
        if wait:
            with self._cond:
                while True:
                    self._queue = [j for j in self._queue
                                   if not j.future.cancelled()]
                    if not self._queue and not (
                            self._running + self._overflow_running):
                        break
                    self._cond.wait(timeout=0.25)
                    if self.backend != "farm":
                        break
            if self.backend != "farm":
                # Converted mid-shutdown: private threads drain it.
                self.shutdown(wait=True)

    def __enter__(self) -> "FarmThreadPoolExecutor":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.shutdown()


# -- registry / dashboard -------------------------------------------------

def _register_pool(pool: FarmThreadPoolExecutor) -> None:
    record = {
        "uid": pool._uid, "department": pool.department,
        "backend": pool.backend, "max_workers": pool._max_workers,
        "thread_name_prefix": pool._thread_name_prefix,
        "created_at": time.time(), "closed": False,
        "ref": weakref.ref(pool, lambda _r, uid=pool._uid:
                           _mark_pool_closed(uid)),
    }
    with _REGISTRY_LOCK:
        _POOL_REGISTRY[pool._uid] = record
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
                _CUMULATIVE.get(
                    "private_threads_avoided_cumulative", 0) \
                + pool._max_workers


def _mark_pool_closed(uid: int) -> None:
    with _REGISTRY_LOCK:
        record = _POOL_REGISTRY.get(uid)
        if record is not None:
            record["closed"] = True


def farm_thread_pool_stats() -> dict[str, Any]:
    """Dashboard data for ThreadPool farm migration.

    Active pools by backend, per-department caps/queues, honest
    thread accounting (private threads avoided by active farm
    pools), cumulative migration counters.  Never creates the
    farm just to report on it."""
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
            "failed": 0, "nested_overflow": 0,
            "work_kind_counts": {}, "kind_route_counts": {}})
        dept["active_pools"] += 1
        pool = rec["ref"]()
        backend = rec["backend"]
        if pool is not None:
            try:
                st = pool.stats()
            except Exception:  # noqa: BLE001 - dashboard never breaks
                st = None
            if st is not None:
                backend = st["backend"]  # may convert mid-life
                dept["pending"] += st["pending"]
                dept["running"] += st["running"]
                dept["submitted"] += st["submitted"]
                dept["completed"] += st["completed"]
                dept["failed"] += st["failed"]
                dept["nested_overflow"] += st["nested_overflow"]
                for field in ("work_kind_counts",
                              "kind_route_counts"):
                    for key, value in st.get(field, {}).items():
                        dept[field][key] = \
                            dept[field].get(key, 0) + value
        dept[{"farm": "farm_pools", "private": "private_pools"}.get(
            backend, "fallback_pools")] += 1
        dept["workers_cap"] += rec["max_workers"]
    return {
        "active_pools": len(active),
        "active_farm_pools": sum(d["farm_pools"]
                                 for d in departments.values()),
        "active_private_pools": sum(d["private_pools"]
                                    for d in departments.values()),
        "active_fallback_pools": sum(d["fallback_pools"]
                                     for d in departments.values()),
        "active_departments": len(departments),
        "departments": dict(sorted(departments.items())),
        "private_threads_avoided_active": sum(
            rec["max_workers"] for rec in active
            if rec["backend"] == "farm"),
        "env_mode": (os.environ.get("NM_THREADPOOL_FARM", "")
                     or "default-farm"),
        "cumulative": cumulative,
        # Lane occupancy is not CPU; capacity + routing truth ride
        # along so dashboards cannot present threads as vCPUs.
        "host_capacity": host_cpu_capacity(),
        "work_routing": work_routing_stats(),
    }


def _self_proof() -> int:
    farm = VirtualCPUFarm(physical_threads=2, elastic=True,
                          max_physical_threads=8)
    try:
        with FarmThreadPoolExecutor(
                max_workers=2, thread_name_prefix="nm-proof-batch",
                farm=farm, work_kind="unknown") as pool:
            assert list(pool.map(lambda n: n * n, range(8))) == \
                [n * n for n in range(8)]

            def nested(n: int) -> int:
                inner = pool.submit(lambda: n + 1)
                return inner.result(timeout=5)

            assert pool.submit(nested, 41).result(timeout=5) == 42
            print(f"farm_executor self-proof OK: stats={pool.stats()}")
    finally:
        farm.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(_self_proof())
