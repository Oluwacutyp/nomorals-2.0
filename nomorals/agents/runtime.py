"""Hybrid execution runtime: threads + processes + asyncio, one scheduler.

Why three substrates instead of one:

* The **GIL** makes threads useless for CPU-bound work. Tokenizing 100k documents,
  embedding batches, and deduping a corpus are CPU-bound, so they need processes.
* **Processes** are expensive to spawn and can only exchange picklable data, so
  they are wrong for HTTP-bound work.
* **asyncio** is the right tool for very high fan-out I/O — 200 concurrent
  downloads — but it cannot host blocking calls without stalling the loop.

Tasks declare their kind; the runtime places them. That single rule is what keeps
a mixed system comprehensible.

Robustness notes that cost real bugs to learn:

* If the process pool cannot be created (Android/Termux, no fork, sandbox), CPU
  tasks **fall back to threads** instead of failing the mission.
* If a task's callable is not picklable, it falls back to a thread rather than
  raising at submit time — the work still gets done.
* Cancellation is cooperative *and* enforced: running tasks get a deadline, and
  the scheduler stops dispatching immediately.
"""

from __future__ import annotations

import asyncio
import concurrent.futures as cf
import concurrent.futures.process  # noqa: F401 -- makes cf.process.BrokenProcessPool resolvable
import multiprocessing
import os
import pickle
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Sequence

from ..core.errors import DeadlineExceeded, TaskCancelled, TaskFailed, classify
from ..core.limits import cap_value, register_cap
from ..core.logging_setup import get_logger
from ..core.platform import detect_platform
from ..core.tasks import Task, TaskGraph, TaskKind, TaskState
from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor

__all__ = ["ExecutionReport", "HybridExecutor", "MAX_SUBAGENTS",
           "max_subagents_live", "run_pickled", "run_pickled_timed"]

_log = get_logger(__name__)


#: Subagent concurrency cap (slice 35): ``NM_MAX_SUBAGENTS`` — most
#: tasks in flight at once. Default 64 (concurrency.max_subagents —
#: the settings default); 0 = unlimited (every ready task
#: dispatches at once); a positive value bounds the in-flight set.
#: The derived fallback ``max(threads, processes) * 2`` applies
#: ONLY when the bound is unset (``max_in_flight=None``) — never
#: for an explicit 0, which used to silently become 16 on an
#: 8-thread box (slice 34 exclusion, fixed here). The module
#: constant is the import-time value; max_subagents_live() re-reads
#: env at call time so the knob takes effect on the next executor
#: construction without a restart (slice 33/34 pattern). The
#: settings validator already said 0 = unlimited
#: (core/config.py); the executor was the part that disagreed.
MAX_SUBAGENTS = register_cap(
    "NM_MAX_SUBAGENTS", 64, area="agents",
    what="most subagent tasks in flight at once (0 = unlimited)",
    protective=True)


def max_subagents_live(fallback: int = 64) -> int:
    """Live subagent cap: env wins when set, else the fallback."""
    if "NM_MAX_SUBAGENTS" in os.environ:
        return max(0, int(cap_value("NM_MAX_SUBAGENTS", 64) or 0))
    return max(0, int(fallback or 0))


def run_pickled(fn: Callable[..., Any], args: tuple, kwargs: dict) -> Any:
    """Module-level trampoline so process-pool payloads stay picklable."""
    return fn(*args, **kwargs)


@dataclass
class _TimedResult:
    """A task's return value plus the queue-free time it took to produce.

    Internal to the executor: every submit path wraps the callable so
    :meth:`HybridExecutor._settle` can separate real execution time from
    queue wait. Picklable (it crosses the process-pool boundary).
    """

    result: Any
    pure_seconds: float = 0.0


def run_pickled_timed(fn: Callable[..., Any], args: tuple, kwargs: dict) -> _TimedResult:
    """Timed :func:`run_pickled`: same trampoline, plus pure execution time."""
    start = time.perf_counter()
    result = fn(*args, **kwargs)
    return _TimedResult(result, time.perf_counter() - start)


def _timed_call(fn: Callable[..., Any], args: tuple, kwargs: dict) -> _TimedResult:
    """Timed call for the thread path (same shape as :func:`run_pickled_timed`)."""
    start = time.perf_counter()
    result = fn(*args, **kwargs)
    return _TimedResult(result, time.perf_counter() - start)


async def _timed_coro(
    factory: Callable[..., Any], args: tuple, kwargs: dict
) -> _TimedResult:
    """Timed call for the async path: awaits the factory's coroutine."""
    start = time.perf_counter()
    result = await factory(*args, **kwargs)
    return _TimedResult(result, time.perf_counter() - start)


@dataclass
class ExecutionReport:
    """What happened during a graph run."""

    total: int = 0
    done: int = 0
    failed: int = 0
    cancelled: int = 0
    skipped: int = 0
    wall_seconds: float = 0.0
    #: Sum of per-task dispatch-to-settle time (``finished_at - started_at``).
    #: INCLUDES queue wait: a task dispatched while all workers were busy
    #: counts the wait as elapsed time. Kept for observability (how long
    #: tasks spent in the system), but it is NOT the serial-equivalent
    #: workload — use :attr:`pure_seconds` for that.
    task_seconds: float = 0.0
    #: Sum of per-task queue-free execution time (what the callables
    #: actually spent running). This is the serial-equivalent workload:
    #: ``pure_seconds / wall_seconds`` is the true parallel speedup.
    #: Failed/cancelled/timed-out tasks contribute 0.0 (their pure time is
    #: unknown — the wrapper never returned — so it is not counted).
    pure_seconds: float = 0.0
    #: Subset of ``pure_seconds`` from CPU tasks that fell back to
    #: threads (no process pool / unpicklable). GIL contention
    #: inflates each such task's measured pure time by roughly the
    #: thread count, so summing them fabricates parallelism that
    #: never happened (wave 71: a serial-forced run reported 3.5x
    #: when the pool was unavailable and 4 CPU burns shared the
    #: GIL). The speedup property caps this subset's contribution
    #: at the wall time it actually occupied.
    cpu_thread_pure_seconds: float = 0.0
    by_kind: dict[str, int] = field(default_factory=dict)
    results: dict[str, Any] = field(default_factory=dict)
    failures: dict[str, str] = field(default_factory=dict)
    #: Process-pool fallbacks (M-15): tasks that could not run in a
    #: process (unpicklable / pool failure) and fell back to threads.
    #: Surfaced in every ExecutionReport so a degraded run is visible.
    process_fallbacks: int = 0
    #: Per-kind fallback counts: kind -> fallbacks (subset of by_kind).
    fallback_by_kind: dict[str, int] = field(default_factory=dict)

    @property
    def speedup_vs_serial(self) -> float:
        """Queue-free per-task time divided by wall time: the true speedup.

        Bounded by the machine's core count, so ~2.0 on a 2-core box means
        the scheduler is keeping both cores busy — not underperforming.
        A serial-forced run (one worker) reports ~1.0. Before T1.2 this
        divided queue-inflated ``task_seconds`` by wall time and reported
        4.46x for work that was actually serial.

        CPU work that fell back to threads contributes at most the
        wall time it occupied: under the GIL its summed pure time
        counts the same core several times over, which is the same
        fiction in a new costume (wave 71).
        """
        if not self.wall_seconds:
            return 0.0
        cpu_thread = min(self.cpu_thread_pure_seconds, self.wall_seconds)
        effective = (self.pure_seconds - self.cpu_thread_pure_seconds
                     + cpu_thread)
        return round(effective / self.wall_seconds, 2)

    def to_dict(self) -> dict[str, Any]:
        return {
            "total": self.total,
            "done": self.done,
            "failed": self.failed,
            "cancelled": self.cancelled,
            "skipped": self.skipped,
            "wall_seconds": round(self.wall_seconds, 3),
            "task_seconds": round(self.task_seconds, 3),
            "pure_seconds": round(self.pure_seconds, 3),
            "cpu_thread_pure_seconds": round(
                self.cpu_thread_pure_seconds, 3),
            "speedup_vs_serial": self.speedup_vs_serial,
            "by_kind": self.by_kind,
            "failures": self.failures,
            "process_fallbacks": self.process_fallbacks,
            "fallback_by_kind": self.fallback_by_kind,
        }


class _AsyncRunner:
    """Owns one event loop on a dedicated thread."""

    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def _ensure(self) -> asyncio.AbstractEventLoop:
        with self._lock:
            if self._loop is not None and self._loop.is_running():
                return self._loop
            self._loop = asyncio.new_event_loop()
            self._thread = threading.Thread(
                target=self._spin, args=(self._loop,), name="nm-asyncio", daemon=True
            )
            self._thread.start()
            return self._loop

    @staticmethod
    def _spin(loop: asyncio.AbstractEventLoop) -> None:
        asyncio.set_event_loop(loop)
        loop.run_forever()

    def submit(self, coro_factory: Callable[[], Any]) -> cf.Future:
        loop = self._ensure()
        return asyncio.run_coroutine_threadsafe(coro_factory(), loop)

    def shutdown(self, timeout: float = 5.0) -> None:
        with self._lock:
            loop, self._loop = self._loop, None
            thread, self._thread = self._thread, None
        if loop is not None:
            loop.call_soon_threadsafe(loop.stop)
        if thread is not None:
            thread.join(timeout=timeout)


def default_process_workers(explicit: int | None = None) -> int:
    """Effective process-pool worker count for :class:`HybridExecutor`.

    Precedence: explicit argument > ``NM_PROCESS_WORKERS`` env var >
    formula ``max(2, cpu_count - 1)``. Env values of 0, negative, or
    non-numeric mean "unset" and fall through to the formula — a worker
    count must be positive to take effect. The old formula
    (``max(1, cpu // 2)``) gave exactly 1 worker on 2-core machines, so
    CPU graphs ran serially while the (then-lying) speedup metric still
    reported parallelism. Pure: no pool is constructed.
    """
    if explicit:
        return int(explicit)
    try:
        env_value = int(os.environ.get("NM_PROCESS_WORKERS", "") or "")
    except (TypeError, ValueError):
        env_value = 0
    if env_value > 0:
        return env_value
    return max(2, (os.cpu_count() or 1) - 1)


class HybridExecutor:
    """Runs a :class:`TaskGraph` across threads, processes, and an event loop."""

    def __init__(
        self,
        *,
        threads: int = 0,
        processes: int = 0,
        use_processes: bool | None = None,
        max_in_flight: int | None = None,
        poll_interval: float = 0.01,
        mp_context: str = "",
    ) -> None:
        cpu = os.cpu_count() or 2
        self.threads = threads or min(32, cpu * 4)
        if use_processes is None:
            # Ask the platform backend instead of sniffing uname: Termux and
            # Android declare process_pool=False (fork is unreliable there),
            # desktop/server platforms declare True.
            use_processes = detect_platform().supports("process_pool")
        self.use_processes = use_processes
        self.processes = default_process_workers(processes if processes else None)
        # Slice 35: None = derive from the pools (the old 0 behaviour);
        # 0 = unlimited (every ready task dispatches at once); a
        # positive value bounds the in-flight set. An explicit 0 must
        # never silently become the derived value again.
        self.max_in_flight = (
            max(self.threads, self.processes) * 2
            if max_in_flight is None
            else max(0, int(max_in_flight))
        )
        self.poll_interval = poll_interval

        self._thread_pool = ThreadPoolExecutor(
            max_workers=self.threads, thread_name_prefix="nm-io",
            # Mixed door: IO tasks + CPU fallbacks. Pool unknown;
            # IO tasks declare per job in submit().
            work_kind="unknown",
        )
        # Process pool is the cpu route by construction (TaskKind.CPU
        # only, picklability probed in submit()).
        self._process_pool_work_kind = "cpu"
        self._process_pool: cf.ProcessPoolExecutor | None = None
        self._process_error = ""
        if self.use_processes:
            self._process_pool, self._process_error = self._build_process_pool(mp_context)
        # CPU-on-thread fallback pool, built lazily on first need.
        # Its width is the process width: CPU tasks that cannot use
        # processes still run at most ``processes``-wide, so an
        # explicit processes=1 stays serial even when the process
        # pool is unavailable, instead of fanning out over the wide
        # IO thread pool and thrashing the GIL (wave 71). A private
        # stdlib pool, not the farm: the width bound is a
        # correctness property here, not a scheduling preference.
        self._cpu_fallback_pool: cf.ThreadPoolExecutor | None = None
        self._cpu_thread_task_ids: set[int] = set()
        self._async = _AsyncRunner()
        self._lock = threading.RLock()
        self.stats = {
            "submitted": 0,
            "thread_tasks": 0,
            "process_tasks": 0,
            "async_tasks": 0,
            "process_fallbacks": 0,
        }

    def _build_process_pool(
        self, mp_context: str
    ) -> tuple[cf.ProcessPoolExecutor | None, str]:
        """Build a process pool that works on this platform's start method.

        ``max_tasks_per_child`` is rejected under ``fork`` (Linux/Termux default),
        so it is only offered to ``spawn``/``forkserver``. Getting this wrong
        silently degrades CPU tasks to threads — the graph still "succeeds" while
        delivering no parallelism at all, which is why it is handled explicitly
        rather than left to a broad except.
        """
        try:
            context = multiprocessing.get_context(mp_context or None)
        except ValueError:
            context = multiprocessing.get_context()
        kwargs: dict[str, Any] = {"max_workers": self.processes, "mp_context": context}
        if context.get_start_method() in {"spawn", "forkserver"}:
            kwargs["max_tasks_per_child"] = 64
        try:
            return cf.ProcessPoolExecutor(**kwargs), ""
        except Exception as first:  # noqa: BLE001 - retry with the minimal argument set
            _log.debug("process pool with %s failed: %s", sorted(kwargs), first)
        try:
            return (
                cf.ProcessPoolExecutor(max_workers=self.processes, mp_context=context),
                "",
            )
        except Exception as exc:  # noqa: BLE001 - degrade, do not die
            message = f"{type(exc).__name__}: {exc}"
            _log.warning("process pool unavailable (%s); CPU tasks will use threads", message)
            return None, message

    # ── lifecycle ────────────────────────────────────────────────────────────
    def shutdown(self, wait: bool = True, timeout: float = 10.0) -> None:
        self._thread_pool.shutdown(wait=wait)
        if self._cpu_fallback_pool is not None:
            self._cpu_fallback_pool.shutdown(wait=wait)
            self._cpu_fallback_pool = None
        if self._process_pool is not None:
            try:
                self._process_pool.shutdown(wait=wait, cancel_futures=True)
            except TypeError:  # pragma: no cover - Python < 3.9
                self._process_pool.shutdown(wait=wait)
            except Exception as exc:  # noqa: BLE001
                _log.debug("process pool shutdown: %s", exc)
        self._async.shutdown(timeout=timeout)

    def __enter__(self) -> "HybridExecutor":
        return self

    def __exit__(self, *exc: object) -> None:
        self.shutdown()

    # ── submission ───────────────────────────────────────────────────────────
    def submit(self, task: Task) -> cf.Future:
        """Place a task on the substrate its ``kind`` implies."""
        self.stats["submitted"] += 1
        if task.kind is TaskKind.CPU and self._process_pool is None:
            # No process substrate at all (platform refusal, pool
            # build failure, retired broken pool): this IS a process
            # fallback and must be counted like the unpicklable one
            # — wave 71's 3.5x fiction hid behind fallbacks=0.
            self.stats["process_fallbacks"] += 1
        if task.kind is TaskKind.CPU and self._process_pool is not None:
            # Probe picklability HERE. ProcessPoolExecutor.submit() pickles lazily
            # on its queue-management thread, so a bad payload does not raise at
            # submit time — it surfaces later as a broken pool, taking every other
            # in-flight task down with it. A cheap pickle.dumps up front turns that
            # into a clean per-task fallback.
            if not self._picklable(task):
                self.stats["process_fallbacks"] += 1
                _log.debug("task %s is not picklable; running it on a thread", task.name)
            else:
                try:
                    future = self._process_pool.submit(
                        run_pickled_timed, task.fn, task.args, task.kwargs
                    )
                    self.stats["process_tasks"] += 1
                    return future
                except (pickle.PicklingError, TypeError, AttributeError, ValueError) as exc:
                    self.stats["process_fallbacks"] += 1
                    _log.debug("task %s rejected by the pool (%s); using a thread", task.name, exc)
                except Exception as exc:  # noqa: BLE001 - broken pool: retire it
                    self.stats["process_fallbacks"] += 1
                    _log.warning("process pool failed (%s); retiring it", exc)
                    self._retire_process_pool()

        if task.kind is TaskKind.ASYNC:
            self.stats["async_tasks"] += 1
            factory = task.fn
            return self._async.submit(
                lambda: _timed_coro(factory, task.args, task.kwargs)
            )

        self.stats["thread_tasks"] += 1
        if task.kind is TaskKind.IO:
            return self._thread_pool.submit_kind(
                _timed_call, task.fn, task.args, task.kwargs,
                work_kind="io")
        # CPU fallback (unpicklable / pool down): runs on the
        # dedicated fallback pool at process width (see __init__),
        # never the wide IO pool — GIL-bound work fanned over IO
        # threads is slower *and* its inflated pure times fabricate
        # speedup. The task id is remembered so run() can report
        # its pure time as CPU-on-thread.
        with self._lock:
            if self._cpu_fallback_pool is None:
                self._cpu_fallback_pool = cf.ThreadPoolExecutor(
                    max_workers=max(1, self.processes),
                    thread_name_prefix="nm-cpu-fallback")
            self._cpu_thread_task_ids.add(id(task))
            pool = self._cpu_fallback_pool
        return pool.submit(_timed_call, task.fn, task.args, task.kwargs)

    @staticmethod
    def _picklable(task: Task) -> bool:
        """Can this task's callable and arguments cross a process boundary?"""
        try:
            pickle.dumps((task.fn, task.args, task.kwargs), protocol=pickle.HIGHEST_PROTOCOL)
        except Exception:  # noqa: BLE001 - any failure means "not picklable"
            return False
        return True

    def _retire_process_pool(self) -> None:
        pool, self._process_pool = self._process_pool, None
        if pool is not None:
            try:
                pool.shutdown(wait=False, cancel_futures=True)
            except Exception:  # noqa: BLE001
                pass

    # ── graph execution ──────────────────────────────────────────────────────
    def run(
        self,
        graph: TaskGraph,
        *,
        on_task_done: Callable[[Task], None] | None = None,
        should_stop: Callable[[], bool] | None = None,
        deadline: float | None = None,
        fail_fast: bool = False,
    ) -> ExecutionReport:
        """Drive the graph to completion, honouring dependencies and cancellation.

        ``deadline`` is an absolute :func:`time.monotonic` timestamp. When it
        passes, undispatched tasks are cancelled and running ones are abandoned.
        """
        started = time.perf_counter()
        report = ExecutionReport(total=len(graph))
        in_flight: dict[cf.Future, Task] = {}
        task_seconds = 0.0
        pure_seconds = 0.0
        cpu_thread_pure_seconds = 0.0

        def _accumulate_pure(task: Task) -> None:
            nonlocal pure_seconds, cpu_thread_pure_seconds
            pure_seconds += task.pure_seconds
            if id(task) in self._cpu_thread_task_ids:
                cpu_thread_pure_seconds += task.pure_seconds

        try:
            while True:
                if graph.cancelled or (should_stop is not None and should_stop()):
                    graph.cancel("cancelled by caller")
                    break
                if deadline is not None and time.monotonic() >= deadline:
                    graph.cancel("deadline exceeded")
                    break
                if graph.is_complete():
                    break

                # Retire finished futures before deciding what to dispatch.
                if in_flight:
                    done, _ = cf.wait(
                        list(in_flight),
                        timeout=self.poll_interval if not graph.ready() else 0,
                        return_when=cf.FIRST_COMPLETED,
                    )
                    for future in done:
                        task = in_flight.pop(future)
                        task_seconds += self._settle(task, future)
                        _accumulate_pure(task)
                        if on_task_done is not None:
                            try:
                                on_task_done(task)
                            except Exception as exc:  # noqa: BLE001 - callback must not kill the run
                                _log.warning("on_task_done raised for %s: %s", task.name, exc)
                        if fail_fast and task.state is TaskState.FAILED:
                            graph.cancel(f"fail-fast after {task.name!r}")

                # Skip tasks that can never run because an ancestor failed.
                for doomed in graph.blocked_by_failure():
                    doomed.state = TaskState.SKIPPED
                    doomed.error = "dependency failed"
                    doomed.finished_at = time.time()

                # Enforce per-task timeouts *while* the graph runs.  A hung
                # thread cannot be killed, so its future is abandoned (the
                # thread finishes on its own and its late result is dropped)
                # and the task fails honestly instead of wedging the loop.
                now = time.time()
                for future, task in list(in_flight.items()):
                    if (
                        task.timeout is not None
                        and task.started_at
                        and not future.done()
                        and now - task.started_at > task.timeout
                    ):
                        future.cancel()
                        in_flight.pop(future, None)
                        task.mark_failed(f"timed out after {task.timeout}s")

                # Slice 35: max_in_flight == 0 means unlimited — dispatch
                # everything ready now. A positive bound still caps the
                # in-flight set; the old code computed a negative slot
                # count at 0 and dispatched nothing.
                ready = graph.ready()
                if self.max_in_flight <= 0:
                    slots = len(ready)
                else:
                    slots = self.max_in_flight - len(in_flight)
                if slots > 0:
                    for task in ready[:slots]:
                        task.mark_running()
                        try:
                            in_flight[self.submit(task)] = task
                        except Exception as exc:  # noqa: BLE001
                            task.mark_failed(f"submit failed: {classify(exc).message}")

                if not in_flight and not graph.ready():
                    # Nothing running and nothing runnable: the graph is stuck on
                    # skipped/failed nodes. Leave rather than spin.
                    break

            # Settle whatever is still in flight. On cancellation this must NOT
            # wait: a cancelled mission has to return promptly, not sit through
            # the slowest abandoned task. Python cannot kill a running thread, so
            # abandonment is cooperative — the result is discarded and the thread
            # finishes on its own.
            for future, task in list(in_flight.items()):
                if graph.cancelled:
                    future.cancel()
                    task.mark_cancelled("cancelled while running")
                    continue
                task_seconds += self._settle(task, future, wait=True)
                _accumulate_pure(task)
        finally:
            pass

        counts = graph.counts()
        report.done = counts.get(TaskState.DONE.value, 0)
        report.failed = counts.get(TaskState.FAILED.value, 0)
        report.cancelled = counts.get(TaskState.CANCELLED.value, 0)
        report.skipped = counts.get(TaskState.SKIPPED.value, 0)
        report.wall_seconds = time.perf_counter() - started
        report.task_seconds = task_seconds
        report.pure_seconds = pure_seconds
        report.cpu_thread_pure_seconds = cpu_thread_pure_seconds
        report.results = graph.results()
        report.failures = graph.failures()
        with self._lock:
            for task in graph.tasks.values():
                report.by_kind[task.kind.value] = report.by_kind.get(task.kind.value, 0) + 1
            # M-15: the executor's own fallback counters ride the report.
            report.process_fallbacks = int(self.stats.get("process_fallbacks") or 0)
        return report

    def _settle(self, task: Task, future: cf.Future, *, wait: bool = False) -> float:
        """Transfer a future's outcome onto the task.

        Returns its wall seconds (dispatch-to-settle, queue wait included)
        for ``task_seconds``. The queue-free figure lands on
        ``task.pure_seconds`` (unwrapped from :class:`_TimedResult`) for
        ``pure_seconds``; it stays 0.0 when the task never completed.
        """
        if not wait and not future.done():
            return 0.0
        if task.timeout is not None and not future.done():
            future.cancel()
        try:
            raw = future.result(timeout=task.timeout if wait else None)
        except cf.TimeoutError:
            future.cancel()
            task.mark_failed(f"timed out after {task.timeout}s")
            return task.duration
        except cf.CancelledError:
            task.mark_cancelled("cancelled while running")
            return task.duration
        except cf.process.BrokenProcessPool as exc:
            # The pool died (OOM kill, segfault in a native extension). Retire it
            # so later tasks use threads, and requeue this one rather than
            # counting infrastructure death as a task failure.
            _log.warning("process pool broke (%s); requeueing %s on a thread", exc, task.name)
            self._retire_process_pool()
            self.stats["process_fallbacks"] += 1
            task.state = TaskState.PENDING
            # Kind stays CPU: the pool is retired, so resubmission
            # takes the counted CPU-thread fallback at process
            # width. Relabelling IO (the old shape) sent it to the
            # wide IO pool and hid it from the fallback accounting.
            task.error = "requeued after broken process pool"
            return 0.0
        except Exception as exc:  # noqa: BLE001 - task errors are data, not crashes
            error = classify(exc)
            if task.attempts <= task.retries:
                task.state = TaskState.PENDING
                task.error = f"retrying ({task.attempts}/{task.retries}): {error.message}"
                return 0.0
            task.mark_failed(f"{error.code}: {error.message}")
            return task.duration
        if isinstance(raw, _TimedResult):
            task.pure_seconds = raw.pure_seconds
            result = raw.result
        else:  # pragma: no cover - every submit path wraps; defensive
            task.pure_seconds = 0.0
            result = raw
        task.mark_done(result)
        return task.duration

    # ── convenience ──────────────────────────────────────────────────────────
    def map_parallel(
        self,
        fn: Callable[[Any], Any],
        items: Sequence[Any],
        *,
        kind: TaskKind = TaskKind.IO,
        chunk_size: int = 1,
        ordered: bool = True,
        timeout: float | None = None,
    ) -> list[Any]:
        """Apply ``fn`` to every item in parallel, preserving input order.

        This is the workhorse for the data-collection and tokenization paths:
        thousands of independent items, no dependencies between them.
        """
        if not items:
            return []
        graph = TaskGraph(name="map")
        if chunk_size > 1:
            chunks = [tuple(items[i : i + chunk_size]) for i in range(0, len(items), chunk_size)]
            for index, chunk in enumerate(chunks):
                graph.add(
                    Task(
                        name=f"chunk{index}",
                        fn=_apply_chunk,
                        args=(fn, chunk),
                        kind=kind,
                        timeout=timeout,
                        metadata={"width": len(chunk)},
                    )
                )
            self.run(graph)
            out: list[Any] = []
            for task in graph.topological_order():
                if task.ok:
                    out.extend(task.result)
                else:
                    out.extend([None] * int(task.metadata.get("width", 0)))
            return out

        for index, item in enumerate(items):
            graph.add(Task(name=f"item{index}", fn=fn, args=(item,), kind=kind, timeout=timeout))
        self.run(graph)
        return [t.result if t.ok else None for t in graph.topological_order()]

    def run_async(self, coro_factory: Callable[[], Any], timeout: float | None = None) -> Any:
        """Run a single coroutine on the managed loop."""
        future = self._async.submit(coro_factory)
        return future.result(timeout=timeout)

    def stats_snapshot(self) -> dict[str, Any]:
        return {
            **self.stats,
            "threads": self.threads,
            "processes": self.processes if self._process_pool else 0,
            "process_pool_error": self._process_error or None,
        }


def _apply_chunk(fn: Callable[[Any], Any], chunk: tuple) -> list[Any]:
    return [fn(item) for item in chunk]


