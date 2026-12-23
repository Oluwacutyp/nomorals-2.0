"""Remote VCPUs: one farm across phone / laptop / workstation / Kaggle GPU.

The local :class:`~nomorals.workspace.vcpu.VirtualCPU` farm runs on one
machine.  This module extends it across machines: a :class:`RemoteFarm`
holds :class:`RemoteWorker` descriptors (host, capability set, GPU flag)
and routes each submission to the best worker for the job, with
fallback to local execution when the remote worker fails.

Honesty rules (this module is a scheduler, not a transport):

* A worker executes through its ``runner`` callable —
  ``runner(fn, args, kwargs) -> result``.  The default runner runs the
  callable in a local thread pool, which is how tests and single-machine
  deployments use the farm (each "remote" worker is a real, isolated
  execution slot with its own load accounting).  A real deployment
  injects a transport runner (SSH / mesh / HTTP) that ships the
  callable to the host named in the descriptor — the farm never
  pretends a local run happened on another machine.
* :meth:`RemoteFarm.submit` returns a ``Future[RemoteResult]``.  The
  result always says which worker ran it and whether it fell back to
  local — result routing is observable, never implied.
* Fallback is fail-closed on accounting: a failed remote attempt is
  counted (``stats["remote_failures"]``) and the local re-run is
  recorded as ``fallback=True`` on the result, so a caller can tell a
  degraded run from a clean remote one.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable

__all__ = [
    "RemoteWorker",
    "RemoteResult",
    "RemoteFarm",
    "PeerCapacity", "PeerDown", "BorrowOutcome", "BorrowFarm",
    "IdempotencyLedger", "process_pool_peer", "remote_farm_peer",
    "CAPABILITY_CPU",
    "CAPABILITY_GPU",
    "CAPABILITY_IO",
    "CAPABILITY_TRAIN",
]


def _lanes_truth() -> Any:
    """Lazy lanes import (classification/host truth) — remote_vcpu
    stays importable standalone without the core package cycle."""
    from ..core import lanes
    return lanes

CAPABILITY_CPU = "cpu"
CAPABILITY_GPU = "gpu"
CAPABILITY_IO = "io"
CAPABILITY_TRAIN = "train"

#: Default thread-pool size per simulated worker slot.
_DEFAULT_POOL = 2


@dataclass(frozen=True)
class RemoteWorker:
    """One machine in the farm.

    ``host`` is the address the transport runner dials (``"local"`` for
    the in-process slot).  ``capabilities`` names what the host can do
    (``cpu`` / ``gpu`` / ``io`` / ``train``).  ``gpu`` is kept as its
    own flag as well because GPU presence is the most common routing
    question.  ``latency_ms`` is the measured/known round-trip cost and
    feeds the picker: a far GPU loses to a near CPU for tiny jobs.
    """

    name: str
    host: str = "local"
    capabilities: frozenset[str] = frozenset({CAPABILITY_CPU})
    gpu: bool = False
    latency_ms: float = 0.0
    max_concurrent: int = _DEFAULT_POOL

    def can_run(self, required: frozenset[str]) -> bool:
        """True when this worker covers every required capability."""
        return required <= set(self.capabilities)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "host": self.host,
            "capabilities": sorted(self.capabilities),
            "gpu": self.gpu,
            "latency_ms": self.latency_ms,
            "max_concurrent": self.max_concurrent,
        }


@dataclass
class RemoteResult:
    """A completed remote submission, with its routing attached."""

    result: Any = None
    worker: str = ""
    host: str = ""
    route: str = "local"  # "remote" | "local" | "local-fallback"
    fallback: bool = False
    error: str = ""
    duration_s: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "worker": self.worker,
            "host": self.host,
            "route": self.route,
            "fallback": self.fallback,
            "error": self.error,
            "duration_s": round(self.duration_s, 3),
            "has_result": self.result is not None,
        }


class RemoteFarm:
    """Route work across :class:`RemoteWorker` hosts, fallback local.

    Usage::

        farm = RemoteFarm()
        farm.register(RemoteWorker("kaggle", host="kaggle-gpu",
        ...                        capabilities=frozenset({"cpu", "gpu", "train"}),
        ...                        gpu=True, latency_ms=120))
        fut = farm.submit(train_step, batch, require={"train", "gpu"})
        res = fut.result()          # RemoteResult — check res.route
        print(res.result)

    The ``runner`` per worker defaults to a local thread pool.  Pass a
    real transport (``runner=(fn, args, kwargs) -> result``) to
    :meth:`register` to execute on the actual host.
    """

    def __init__(self, *, local_workers: int = 0,
                 fallback_local: bool = True) -> None:
        # local_workers=0 = auto: sized to the machine (a 1-thread
        # local fallback serialised every fallback behind one slow
        # task).  Explicit values win; capability is identical at
        # every size, only scheduling width adapts.
        self.fallback_local = bool(fallback_local)
        self._workers: dict[str, RemoteWorker] = {}
        self._runners: dict[str, Callable[..., Any]] = {}
        #: Envelope runners: worker name -> ``runner(envelope_dict)
        #: -> result dict``.  An envelope runner is how a serializable
        #: :class:`~nomorals.workspace.spawn.TaskEnvelope` reaches a
        #: real remote box (hub-HTTP via ``HubEnvelopeRunner``); a
        #: worker without one runs envelopes locally and says so
        #: (``route="local"``), never pretending a remote run.
        self._envelope_runners: dict[str, Callable[..., Any]] = {}
        self._pools: dict[str, ThreadPoolExecutor] = {}
        self._inflight: dict[str, int] = {}
        self._lock = threading.Lock()
        self.stats = {
            "submitted": 0,
            "remote_ok": 0,
            "remote_failures": 0,
            "local_fallback": 0,
            "local_ok": 0,
        }
        # The local slot is always present — the fallback target and the
        # worker of last resort when no remote covers the capability.
        if int(local_workers or 0) > 0:
            local_n = int(local_workers)
        else:
            # Wave 17: effective CPUs (affinity/cgroup), not raw
            # cpu_count.  These are IO lane threads; CPU-bound work
            # routes to process/mesh capacity, not more threads.
            try:
                effective = _lanes_truth().host_cpu_capacity()[
                    "effective_cpus"]
            except Exception:  # noqa: BLE001 - standalone fallback
                import os
                effective = float(os.cpu_count() or 4)
            local_n = max(4, min(32, int(effective * 2)))
        self.local_workers = local_n
        self._local_pool = ThreadPoolExecutor(
            max_workers=local_n,
            thread_name_prefix="remote-farm-local")
        # Generic local fallback door: physics per job (submit_routed
        # classifies); the pool itself is honest unknown.
        self._local_pool.work_kind = "unknown"  # type: ignore[attr-defined]
        self._shutdown = False
        self._local_inflight = 0

    @staticmethod
    def _resolve(future: Future, result: "RemoteResult") -> None:
        try:
            if not future.done():
                future.set_result(result)
        except Exception:  # noqa: BLE001 - cancelled concurrently
            pass

    # ── registration ────────────────────────────────────────────────────

    def register(self, worker: RemoteWorker,
                 *, runner: Callable[..., Any] | None = None) -> None:
        """Add (or replace) a worker. ``runner`` is the transport; when
        omitted the worker runs in its own local thread pool."""
        old_pool = None
        with self._lock:
            self._workers[worker.name] = worker
            self._inflight.setdefault(worker.name, 0)
            if runner is not None:
                self._runners[worker.name] = runner
            else:
                self._runners.pop(worker.name, None)
            # Every worker gets a bounded pool — transport runners
            # included.  Before, a runner executed on an unbounded
            # thread-per-submit, so max_concurrent was fiction for
            # exactly the real remote workers it describes.
            old_pool = self._pools.get(worker.name)
            self._pools[worker.name] = ThreadPoolExecutor(
                max_workers=max(1, int(worker.max_concurrent)),
                thread_name_prefix=f"remote-farm-{worker.name}")
            # Per-worker dispatch threads wait on the network.
            self._pools[worker.name].work_kind = "io"  # type: ignore[attr-defined]
        if old_pool is not None:
            old_pool.shutdown(wait=False, cancel_futures=True)

    def unregister(self, name: str) -> bool:
        with self._lock:
            if name not in self._workers:
                return False
            del self._workers[name]
            self._runners.pop(name, None)
            self._envelope_runners.pop(name, None)
            pool = self._pools.pop(name, None)
            self._inflight.pop(name, None)
        if pool is not None:
            pool.shutdown(wait=False, cancel_futures=True)
        return True

    def workers(self) -> list[RemoteWorker]:
        with self._lock:
            return list(self._workers.values())

    # ── picking ─────────────────────────────────────────────────────────

    def pick_worker(self, require: frozenset[str] | set[str] | None = None,
                    *, prefer_gpu: bool = False) -> RemoteWorker | None:
        """Best worker for the requirement, or None when no worker
        covers it (the caller then falls back to local).

        Score: workers that cover the requirement rank by
        ``inflight / max_concurrent`` (load) plus a latency penalty, so
        a busy GPU loses to an idle CPU for small jobs and a far host
        loses to a near one.  ``prefer_gpu`` breaks ties toward GPU
        hosts when the job can use one.
        """
        required = frozenset(require or ())
        with self._lock:
            candidates = [w for w in self._workers.values()
                          if w.can_run(required)]
            if prefer_gpu:
                gpu_only = [w for w in candidates if w.gpu]
                if gpu_only:
                    candidates = gpu_only
            if not candidates:
                return None

            def score(w: RemoteWorker) -> tuple[float, float, str]:
                load = self._inflight.get(w.name, 0) / max(
                    1, w.max_concurrent)
                # latency penalty: 100ms ≈ 0.1 load — near hosts win ties
                return (load + w.latency_ms / 1000.0,
                        w.latency_ms, w.name)

            return min(candidates, key=score)

    # ── submission ──────────────────────────────────────────────────────

    def submit(self, fn: Callable[..., Any], *args: Any,
               require: frozenset[str] | set[str] | None = None,
               prefer_gpu: bool = False, work_kind: str = "",
               timeout_s: float = 30.0,
               **kwargs: Any) -> "Future[RemoteResult]":
        """Route ``fn(*args, **kwargs)`` to the best worker.

        Returns a ``Future[RemoteResult]``.  When the picked remote
        worker raises and ``fallback_local`` is set, the task re-runs
        locally and the result carries ``route="local-fallback"`` and
        ``fallback=True``.  With fallback disabled the remote exception
        surfaces on the result's ``error`` and ``result`` stays None —
        the Future itself never raises, so routing failures are data.
        """
        with self._lock:
            self.stats["submitted"] += 1
        # Wave 17 work physics: explicit cpu requires a cpu-capable
        # worker (mesh borrowing); blocking_native never runs on a
        # lane thread — sacrificial local process with timeout.
        classification = _lanes_truth().classify_work(
            fn, explicit=work_kind) if work_kind else None
        if classification and classification["routes"] and \
                classification["kind"] == "blocking_native":
            future: Future = Future()
            routed, _route = _lanes_truth().run_blocking_native(
                fn, args, kwargs, timeout_s=timeout_s)

            def _sacrificial_done(done_f: Future) -> None:
                if done_f.exception() is not None:
                    self._resolve(future, RemoteResult(
                        worker="local-sacrificial", host="local",
                        route="sacrificial-process",
                        error=f"{type(done_f.exception()).__name__}: "
                              f"{done_f.exception()}"))
                else:
                    self._resolve(future, RemoteResult(
                        result=done_f.result(),
                        worker="local-sacrificial", host="local",
                        route="sacrificial-process"))

            routed.add_done_callback(_sacrificial_done)
            return future
        if classification and classification["kind"] == "cpu" \
                and not require:
            require = {CAPABILITY_CPU}
        worker = self.pick_worker(require, prefer_gpu=prefer_gpu)
        future: Future = Future()
        if worker is None:
            self._run_local(future, fn, args, kwargs, route="local")
            return future
        # Reserve at submit time, not when a dispatch thread happens
        # to run: otherwise a burst all picks the same "idle" worker
        # before any inflight count moves (herd), and load accounting
        # lies exactly under saturation.
        with self._lock:
            self._inflight[worker.name] = \
                self._inflight.get(worker.name, 0) + 1
        self._run_remote(future, worker, fn, args, kwargs, reserved=True)
        return future

    def _run_remote(self, future: Future, worker: RemoteWorker,
                    fn: Callable[..., Any], args: tuple,
                    kwargs: dict, *, reserved: bool = False) -> None:
        if not reserved:
            with self._lock:
                self._inflight[worker.name] = \
                    self._inflight.get(worker.name, 0) + 1
        def _do() -> Any:
            runner = self._runners.get(worker.name)
            if runner is not None:
                return runner(fn, args, kwargs)
            return fn(*args, **kwargs)
        started = time.perf_counter()
        pool = self._pools.get(worker.name)
        if pool is None:  # unregistered between pick and dispatch
            with self._lock:
                self._inflight[worker.name] = max(
                    0, self._inflight.get(worker.name, 1) - 1)
                self.stats["remote_failures"] += 1
            if self.fallback_local:
                with self._lock:
                    self.stats["local_fallback"] += 1
                self._run_local(future, fn, args, kwargs,
                                route="local-fallback",
                                fallback_error="worker unregistered")
            else:
                self._resolve(future, RemoteResult(
                    worker=worker.name, host=worker.host, route="remote",
                    error="worker unregistered before dispatch",
                    duration_s=time.perf_counter() - started))
            return
        def _done(pool_future: Future) -> None:
            try:
                result = pool_future.result()
            except BaseException as exc:  # noqa: BLE001 - fallback path
                with self._lock:
                    self._inflight[worker.name] = max(
                        0, self._inflight.get(worker.name, 1) - 1)
                    self.stats["remote_failures"] += 1
                if self.fallback_local and not future.cancelled():
                    with self._lock:
                        self.stats["local_fallback"] += 1
                    self._run_local(future, fn, args, kwargs,
                                    route="local-fallback",
                                    fallback_error=str(exc))
                    return
                self._resolve(future, RemoteResult(
                    worker=worker.name, host=worker.host, route="remote",
                    error=f"{type(exc).__name__}: {exc}",
                    duration_s=time.perf_counter() - started))
                return
            with self._lock:
                self._inflight[worker.name] = max(
                    0, self._inflight.get(worker.name, 1) - 1)
                self.stats["remote_ok"] += 1
            self._resolve(future, RemoteResult(
                result=result, worker=worker.name, host=worker.host,
                route="remote",
                duration_s=time.perf_counter() - started))
        try:
            pool.submit(_do).add_done_callback(_done)
        except RuntimeError as exc:  # pool shut down
            with self._lock:
                self._inflight[worker.name] = max(
                    0, self._inflight.get(worker.name, 1) - 1)
            self._resolve(future, RemoteResult(
                worker=worker.name, host=worker.host, route="remote",
                error=f"{type(exc).__name__}: {exc}",
                duration_s=time.perf_counter() - started))

    def _run_local(self, future: Future, fn: Callable[..., Any],
                   args: tuple, kwargs: dict, *, route: str,
                   fallback_error: str = "") -> None:
        started = time.perf_counter()
        with self._lock:
            self._local_inflight += 1
        def _done(pool_future: Future) -> None:
            with self._lock:
                self._local_inflight = max(0, self._local_inflight - 1)
            try:
                result = pool_future.result()
            except BaseException as exc:  # noqa: BLE001 - reported
                self._resolve(future, RemoteResult(
                    worker="local", host="local", route=route,
                    fallback=(route == "local-fallback"),
                    error=(fallback_error + " | " if fallback_error else "")
                    + f"{type(exc).__name__}: {exc}",
                    duration_s=time.perf_counter() - started))
                return
            with self._lock:
                self.stats["local_ok"] += 1
            self._resolve(future, RemoteResult(
                result=result, worker="local", host="local", route=route,
                fallback=(route == "local-fallback"),
                error=fallback_error,
                duration_s=time.perf_counter() - started))
        try:
            self._local_pool.submit(fn, *args, **kwargs) \
                .add_done_callback(_done)
        except RuntimeError as exc:  # pool shut down: honest result
            with self._lock:
                self._local_inflight = max(0, self._local_inflight - 1)
            self._resolve(future, RemoteResult(
                worker="local", host="local", route=route,
                fallback=(route == "local-fallback"),
                error=f"{type(exc).__name__}: {exc}",
                duration_s=time.perf_counter() - started))

    def register_envelope_runner(self, name: str,
                                 runner: Callable[..., Any]) -> None:
        """Register the transport for serializable envelopes on worker
        ``name``: ``runner(envelope_dict) -> result dict``.  This is
        the envelope form of the ``runner=`` injection point — the one
        a real remote box needs, since live callables cannot cross a
        network.  See ``nomorals.workspace.spawn.make_remote_farm_runner``
        for the hub-HTTP runner and ``HubEnvelopeRunner``."""
        with self._lock:
            if name not in self._workers:
                raise KeyError(f"unknown remote worker: {name}")
            self._envelope_runners[name] = runner

    def submit_envelope(self, envelope: Any,
                        require: frozenset[str] | set[str] | None = None,
                        prefer_gpu: bool = False) -> "Future[RemoteResult]":
        """Route a serializable :class:`TaskEnvelope` to the best
        worker.  Returns ``Future[RemoteResult]`` whose ``result`` is
        the envelope result dict.  A worker with an envelope runner
        runs it remotely (``route="remote"``); without one the
        envelope runs locally via its handler (``route="local"`` —
        honest, never a fake remote).  A failed remote attempt falls
        back to local when ``fallback_local`` is set, recorded as
        ``route="local-fallback"``."""
        from .spawn import TaskEnvelope, execute_envelope
        if not isinstance(envelope, TaskEnvelope):
            envelope = TaskEnvelope.from_dict(dict(envelope))
        envelope.validate()
        with self._lock:
            self.stats["submitted"] += 1
        worker = self.pick_worker(require, prefer_gpu=prefer_gpu)
        future: Future = Future()
        if worker is None:
            self._run_envelope_local(future, envelope)
            return future
        with self._lock:
            self._inflight[worker.name] = \
                self._inflight.get(worker.name, 0) + 1
        self._run_envelope_remote(future, worker, envelope, reserved=True)
        return future

    def _run_envelope_remote(self, future: Future, worker: RemoteWorker,
                             envelope: Any, *,
                             reserved: bool = False) -> None:
        from .spawn import execute_envelope
        if not reserved:
            with self._lock:
                self._inflight[worker.name] = \
                    self._inflight.get(worker.name, 0) + 1

        def _do() -> None:
            started = time.perf_counter()
            runner = self._envelope_runners.get(worker.name)
            try:
                if runner is not None:
                    outcome = runner(envelope.to_dict())
                else:
                    outcome = execute_envelope(envelope)
                    route = "local"
                    with self._lock:
                        self._inflight[worker.name] = max(0, self._inflight.get(worker.name, 1) - 1)
                        self.stats["local_ok"] += 1
                    self._resolve(future, RemoteResult(
                        result=outcome.get("result"), worker=worker.name,
                        host=worker.host, route=route,
                        error="" if outcome.get("ok") else str(outcome.get("error") or ""),
                        duration_s=time.perf_counter() - started))
                    return
                route = "remote"
            except Exception as exc:  # noqa: BLE001 — fallback path below
                with self._lock:
                    self._inflight[worker.name] = max(0, self._inflight.get(worker.name, 1) - 1)
                    self.stats["remote_failures"] += 1
                if self.fallback_local:
                    with self._lock:
                        self.stats["local_fallback"] += 1
                    self._run_envelope_local(
                        future, envelope, route="local-fallback",
                        fallback_error=str(exc))
                    return
                self._resolve(future, RemoteResult(
                    worker=worker.name, host=worker.host, route="remote",
                    error=f"{type(exc).__name__}: {exc}",
                    duration_s=time.perf_counter() - started))
                return
            with self._lock:
                self._inflight[worker.name] = max(0, self._inflight.get(worker.name, 1) - 1)
                self.stats["remote_ok"] += 1
            if isinstance(outcome, dict) and not outcome.get("ok", True):
                self._resolve(future, RemoteResult(
                    result=None, worker=worker.name, host=worker.host,
                    route=route, error=str(outcome.get("error") or ""),
                    duration_s=time.perf_counter() - started))
                return
            self._resolve(future, RemoteResult(
                result=outcome.get("result") if isinstance(outcome, dict) else outcome,
                worker=worker.name, host=worker.host, route=route,
                duration_s=time.perf_counter() - started))

        pool = self._pools.get(worker.name)
        if pool is not None:
            try:
                pool.submit(_do)
                return
            except RuntimeError:
                pass
        threading.Thread(target=_do,
                         name=f"remote-farm-envelope-{worker.name}",
                         daemon=True).start()

    def _run_envelope_local(self, future: Future, envelope: Any, *,
                            route: str = "local",
                            fallback_error: str = "") -> None:
        from .spawn import execute_envelope

        def _do() -> None:
            started = time.perf_counter()
            with self._lock:
                self._local_inflight += 1
            try:
                outcome = execute_envelope(envelope)
            except Exception as exc:  # noqa: BLE001 - reported on result
                with self._lock:
                    self._local_inflight -= 1
                self._resolve(future, RemoteResult(
                    worker="local", host="local", route=route,
                    fallback=(route == "local-fallback"),
                    error=(fallback_error + " | " if fallback_error else "")
                    + f"{type(exc).__name__}: {exc}",
                    duration_s=time.perf_counter() - started))
                return
            with self._lock:
                self._local_inflight -= 1
                self.stats["local_ok"] += 1
            err = ""
            if fallback_error:
                err = fallback_error
            if not outcome.get("ok", True):
                err = (err + " | " if err else "") + str(outcome.get("error") or "")
            self._resolve(future, RemoteResult(
                result=outcome.get("result") if isinstance(outcome, dict) else outcome,
                worker="local", host="local", route=route,
                fallback=(route == "local-fallback"),
                error=err,
                duration_s=time.perf_counter() - started))

        try:
            self._local_pool.submit(_do)
        except RuntimeError:
            threading.Thread(target=_do,
                             name="remote-farm-envelope-local",
                             daemon=True).start()

    # ── reporting ───────────────────────────────────────────────────────

    def to_dict(self) -> dict[str, Any]:
        with self._lock:
            return {
                "workers": [w.to_dict() for w in self._workers.values()],
                "inflight": dict(self._inflight),
                "local_inflight": self._local_inflight,
                "fallback_local": self.fallback_local,
                "stats": dict(self.stats),
            }

    def shutdown(self, *, wait: bool = False) -> None:
        self._shutdown = True
        """Stop the pools. ``wait=False`` (default) returns immediately;
        in-flight work already handed to a pool still completes."""
        self._local_pool.shutdown(wait=wait, cancel_futures=True)
        with self._lock:
            pools = list(self._pools.values())
            self._pools.clear()
        for pool in pools:
            pool.shutdown(wait=wait, cancel_futures=True)


# ── Borrowed capacity: small hosts borrow farm space ─────────────────
# A 1-2 thread host keeps full capability (same virtual cores, lanes,
# context, model) and borrows *execution space* when its local farm
# saturates: mesh peers/shards (via RemoteFarm / envelope runners),
# a local process pool (real CPU beyond the GIL), or any injected
# runner.  Borrowing is transparent to the caller (plain Future) and
# honest in accounting (route/peer/attempts on BorrowOutcome, stats).
# No peers -> honest local execution, borrowing_available=False.
# Peer death -> local fallback, exactly-once-ish: a peer that dies
# before starting (PeerDown) is always safe to re-run locally; a
# peer that may have executed is only re-run when the job is marked
# idempotent or carries an idempotency key recorded in the ledger
# (a completed key returns the recorded result, never re-executes).
# Non-idempotent ambiguous failures surface as errors instead of
# silently duplicating side effects.  Owner work is never borrowed:
# it stays on the local reserved lane.  Per-key FIFO holds across
# routes: same-key jobs dispatch strictly in submission order.


class PeerDown(RuntimeError):
    """Peer died/unreachable *before* starting the job.

    Raising this from a runner is a promise the job did not execute,
    so local fallback cannot duplicate side effects."""


class IdempotencyLedger:
    """Completed-result ledger keyed by idempotency token.

    ``claim`` returns the recorded result for a completed token
    (dedupe hit) or None; ``complete`` records it.  Bounded FIFO
    eviction; thread-safe.  This is the exactly-once-ish anchor for
    borrow fallback — durable exactly-once across machines remains
    the mesh shard inbox's job (dedupe by msg_id), and a runner that
    forwards the token to a shard gets that guarantee there."""

    def __init__(self, max_entries: int = 10000) -> None:
        self.max_entries = max(1, int(max_entries))
        self._done: dict[str, Any] = {}
        self._lock = threading.Lock()
        self.hits = 0

    def claim(self, token: str) -> tuple[bool, Any]:
        with self._lock:
            if token in self._done:
                self.hits += 1
                return True, self._done[token]
            return False, None

    def complete(self, token: str, result: Any) -> None:
        with self._lock:
            self._done[token] = result
            while len(self._done) > self.max_entries:
                self._done.pop(next(iter(self._done)))


@dataclass
class PeerCapacity:
    """Borrowable execution space.

    ``runner(fn, args, kwargs, token) -> result`` executes elsewhere
    (mesh peer, shard envelope, process pool).  Raise
    :class:`PeerDown` when the job provably did not start."""

    name: str
    runner: Callable[..., Any]
    max_concurrent: int = 2
    latency_ms: float = 0.0
    kind: str = "peer"          # peer | process-pool | mesh-shard
    inflight: int = 0
    failures: int = 0
    successes: int = 0
    circuit_open_until: float = 0.0
    close: Callable[[], None] | None = None  # e.g. process-pool shutdown

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "kind": self.kind,
                "max_concurrent": self.max_concurrent,
                "inflight": self.inflight, "failures": self.failures,
                "successes": self.successes,
                "latency_ms": self.latency_ms,
                "circuit_open": time.monotonic() < self.circuit_open_until}


@dataclass
class BorrowOutcome:
    result: Any = None
    route: str = "local"        # local | borrowed | local-fallback
    peer: str = ""
    attempts: int = 1
    deduped: bool = False
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"route": self.route, "peer": self.peer,
                "attempts": self.attempts, "deduped": self.deduped,
                "error": self.error}


class BorrowFarm:
    """Local VirtualCPUFarm + borrowed peer/process capacity.

    Borrow decision: non-owner work borrows when local pending real
    work reaches ``borrow_threshold`` (or ``always_borrow``) and a
    peer has a free slot with its circuit closed.  Otherwise local.
    Peer failure opens its circuit for ``circuit_cooldown_s`` after
    ``circuit_failures`` consecutive failures; work falls back local
    meanwhile — capacity degrades, capability never does."""

    def __init__(self, local_farm: Any, peers: list[PeerCapacity] | None = None,
                 *, borrow_threshold: int = 4, always_borrow: bool = False,
                 circuit_failures: int = 2,
                 circuit_cooldown_s: float = 5.0,
                 ledger: IdempotencyLedger | None = None) -> None:
        self.local = local_farm
        self.borrow_threshold = max(0, int(borrow_threshold))
        self.always_borrow = bool(always_borrow)
        self.circuit_failures = max(1, int(circuit_failures))
        self.circuit_cooldown_s = max(0.0, float(circuit_cooldown_s))
        self.ledger = ledger or IdempotencyLedger()
        self._peers: dict[str, PeerCapacity] = {}
        self._lock = threading.Lock()
        self._key_queues: dict[str, list[dict]] = {}
        self._key_active: set[str] = set()
        self._seq = 0
        self.stats = {"submitted": 0, "local": 0, "borrowed": 0,
                      "local_fallback": 0, "peer_failures": 0,
                      "deduped": 0, "owner_local": 0,
                      "ambiguous_no_rerun": 0}
        for peer in peers or []:
            self.add_peer(peer)

    # -- peers ---------------------------------------------------------
    def add_peer(self, peer: PeerCapacity) -> None:
        with self._lock:
            self._peers[peer.name] = peer

    def remove_peer(self, name: str) -> bool:
        with self._lock:
            return self._peers.pop(name, None) is not None

    @property
    def borrowing_available(self) -> bool:
        with self._lock:
            return bool(self._peers)

    def _pick_peer_locked(self) -> PeerCapacity | None:
        now = time.monotonic()
        candidates = [p for p in self._peers.values()
                      if p.inflight < max(1, p.max_concurrent)
                      and now >= p.circuit_open_until]
        if not candidates:
            return None
        return min(candidates,
                   key=lambda p: (p.inflight / max(1, p.max_concurrent)
                                  + p.latency_ms / 1000.0, p.name))

    # -- submission ------------------------------------------------------
    def submit(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Future:
        """Transparent submit: Future of the plain result."""
        routed = self.submit_routed(fn, *args, **kwargs)
        plain: Future = Future()

        def _done(f: Future) -> None:
            try:
                outcome = f.result()
            except BaseException as exc:  # noqa: BLE001
                if not plain.done():
                    plain.set_exception(exc)
                return
            if outcome.error:
                if not plain.done():
                    plain.set_exception(RuntimeError(outcome.error))
            elif not plain.done():
                plain.set_result(outcome.result)

        routed.add_done_callback(_done)
        return plain

    def submit_routed(self, fn: Callable[..., Any], *args: Any,
                      vcore: str = "", group: str = "",
                      department: str = "", command: str = "",
                      priority: int = 10, key: str | None = None,
                      label: str = "", idempotent: bool = False,
                      idempotency_key: str = "",
                      borrow: bool | None = None,
                      work_kind: str = "", timeout_s: float = 30.0,
                      **kwargs: Any) -> "Future[BorrowOutcome]":
        """Submit with route accounting.  ``priority<=0`` is owner
        (never borrowed).  ``borrow`` forces/forbids borrowing.
        Explicit ``work_kind="cpu"`` borrows process/mesh capacity
        by default (threads do not scale past the GIL);
        ``"blocking_native"`` runs in a sacrificial process with
        ``timeout_s`` kill; ``"io"`` stays on farm lanes."""
        with self._lock:
            self.stats["submitted"] += 1
            self._seq += 1
            seq = self._seq
        # Only caller-supplied tokens enter the ledger: an invented
        # token would fake idempotency the job never promised.
        token = idempotency_key
        classification = _lanes_truth().classify_work(
            fn, explicit=work_kind, label=label)
        job = {"fn": fn, "args": args, "kwargs": kwargs, "vcore": vcore,
               "group": group, "department": department,
               "command": command, "priority": int(priority),
               "key": str(key) if key is not None else None,
               "label": label, "idempotent": bool(idempotent),
               "token": token, "borrow": borrow,
               "work_kind": classification["kind"],
               "work_routes": bool(classification["routes"]),
               "timeout_s": float(timeout_s),
               "future": Future()}
        with self._lock:
            kinds = self.stats.setdefault("work_kind_counts", {})
            kinds[classification["kind"]] = \
                kinds.get(classification["kind"], 0) + 1
        if job["key"] is None:
            self._dispatch(job)
        else:
            with self._lock:
                queue = self._key_queues.setdefault(job["key"], [])
                queue.append(job)
                start = job["key"] not in self._key_active
                if start:
                    self._key_active.add(job["key"])
                    queue.pop(0)
            if start:
                self._dispatch(job)
        return job["future"]

    def _dispatch(self, job: dict) -> None:
        hit, recorded = self.ledger.claim(job["token"]) \
            if job["token"] else (False, None)
        if hit:
            with self._lock:
                self.stats["deduped"] += 1
            self._resolve(job, BorrowOutcome(
                result=recorded, route="local", attempts=0,
                deduped=True))
            return
        owner = job["priority"] <= 0
        # Blocking-native: sacrificial process, timeout kill — never
        # a lane thread, never a peer thread it could wedge.
        if job.get("work_routes") and \
                job.get("work_kind") == "blocking_native":
            routed, route = _lanes_truth().run_blocking_native(
                job["fn"], job["args"], job["kwargs"],
                timeout_s=job.get("timeout_s", 30.0))

            def _blocking_done(done_f: Future) -> None:
                if done_f.exception() is not None:
                    self._resolve(job, BorrowOutcome(
                        route=route, attempts=1,
                        error=f"{type(done_f.exception()).__name__}: "
                              f"{done_f.exception()}"))
                else:
                    if job["token"]:
                        self.ledger.complete(job["token"],
                                             done_f.result())
                    self._resolve(job, BorrowOutcome(
                        result=done_f.result(), route=route,
                        attempts=1))

            routed.add_done_callback(_blocking_done)
            return
        peer = None
        if not owner and job["borrow"] is not False:
            local_pending = 0
            try:
                local_pending = self.local.pending_count(
                    include_idle=False)
            except Exception:  # noqa: BLE001 - duck-typed local farm
                local_pending = 0
            # CPU-bound work borrows by physics, not by queue depth:
            # local lanes cannot give it another core.
            want = (job["borrow"] is True or self.always_borrow
                    or (job.get("work_routes")
                        and job.get("work_kind") == "cpu")
                    or local_pending >= self.borrow_threshold)
            if want:
                with self._lock:
                    peer = self._pick_peer_locked()
                    if peer is not None:
                        peer.inflight += 1
        if peer is None:
            if job.get("work_routes") and \
                    job.get("work_kind") == "cpu" and not owner:
                # No peer to borrow: local process pool is still
                # real CPU beyond the GIL (owner cpu stays on the
                # reserved lane unless declared via farm submit).
                routed, route = _lanes_truth().run_cpu_bound(
                    job["fn"], job["args"], job["kwargs"])

                def _cpu_done(done_f: Future) -> None:
                    if done_f.exception() is not None:
                        self._resolve(job, BorrowOutcome(
                            route=route, attempts=1,
                            error=f"{type(done_f.exception()).__name__}"
                                  f": {done_f.exception()}"))
                    else:
                        if job["token"]:
                            self.ledger.complete(job["token"],
                                                 done_f.result())
                        self._resolve(job, BorrowOutcome(
                            result=done_f.result(), route=route,
                            attempts=1))

                routed.add_done_callback(_cpu_done)
                return
            self._run_local(job, route="local", attempts=1,
                            owner=owner)
            return
        threading.Thread(target=self._run_peer, args=(job, peer),
                         daemon=True,
                         name=f"nm-borrow-{peer.name}").start()

    def _run_peer(self, job: dict, peer: PeerCapacity) -> None:
        try:
            result = peer.runner(job["fn"], job["args"], job["kwargs"],
                                 job["token"])
        except PeerDown as exc:
            # Provably did not start: safe local re-run, exactly once.
            self._peer_failed(peer)
            with self._lock:
                self.stats["local_fallback"] += 1
            self._run_local(job, route="local-fallback", attempts=2,
                            fallback_error=f"peer {peer.name} down: {exc}")
            return
        except BaseException as exc:  # noqa: BLE001 - ambiguous
            self._peer_failed(peer)
            if job["idempotent"] or job["token"]:
                # Idempotent / token-carrying: re-run is safe; the
                # ledger dedupes a completion the peer recorded.
                hit, recorded = self.ledger.claim(job["token"])
                if hit:
                    with self._lock:
                        self.stats["deduped"] += 1
                    self._resolve(job, BorrowOutcome(
                        result=recorded, route="borrowed",
                        peer=peer.name, attempts=1, deduped=True))
                    return
                with self._lock:
                    self.stats["local_fallback"] += 1
                self._run_local(
                    job, route="local-fallback", attempts=2,
                    fallback_error=f"peer {peer.name} failed: {exc}")
                return
            with self._lock:
                self.stats["ambiguous_no_rerun"] += 1
            self._resolve(job, BorrowOutcome(
                route="borrowed", peer=peer.name, attempts=1,
                error=f"peer {peer.name} failed ambiguously and job "
                      f"is not idempotent; not re-run: {exc}"))
            return
        with self._lock:
            peer.inflight = max(0, peer.inflight - 1)
            peer.successes += 1
            peer.failures = 0
            self.stats["borrowed"] += 1
        if job["token"]:
            self.ledger.complete(job["token"], result)
        self._resolve(job, BorrowOutcome(result=result, route="borrowed",
                                         peer=peer.name, attempts=1))

    def _peer_failed(self, peer: PeerCapacity) -> None:
        with self._lock:
            peer.inflight = max(0, peer.inflight - 1)
            peer.failures += 1
            self.stats["peer_failures"] += 1
            if peer.failures >= self.circuit_failures:
                peer.circuit_open_until = (
                    time.monotonic() + self.circuit_cooldown_s)

    def _run_local(self, job: dict, *, route: str, attempts: int,
                   owner: bool = False, fallback_error: str = "") -> None:
        try:
            if owner:
                fut = self.local.submit_owner(
                    job["fn"], *job["args"], label=job["label"],
                    **job["kwargs"])
                with self._lock:
                    self.stats["owner_local"] += 1
            else:
                fut = self.local.submit(
                    job["fn"], *job["args"], vcore=job["vcore"],
                    group=job["group"], department=job["department"],
                    command=job["command"], priority=job["priority"],
                    label=job["label"], **job["kwargs"])
        except BaseException as exc:  # noqa: BLE001 - e.g. LaneFull
            self._resolve(job, BorrowOutcome(
                route=route, attempts=attempts,
                error=f"{type(exc).__name__}: {exc}"))
            return

        def _done(f: Future) -> None:
            try:
                result = f.result()
            except BaseException as exc:  # noqa: BLE001
                self._resolve(job, BorrowOutcome(
                    route=route, attempts=attempts,
                    error=(fallback_error + " | " if fallback_error
                           else "") + f"{type(exc).__name__}: {exc}"))
                return
            with self._lock:
                self.stats["local"] += 1
            if job["token"]:
                self.ledger.complete(job["token"], result)
            self._resolve(job, BorrowOutcome(
                result=result, route=route, attempts=attempts,
                error="" if route == "local" else fallback_error))

        fut.add_done_callback(_done)

    def _resolve(self, job: dict, outcome: BorrowOutcome) -> None:
        future = job["future"]
        if not future.done():
            future.set_result(outcome)
        key = job["key"]
        if key is not None:
            nxt = None
            with self._lock:
                queue = self._key_queues.get(key) or []
                if queue:
                    nxt = queue.pop(0)
                else:
                    self._key_active.discard(key)
                    self._key_queues.pop(key, None)
            if nxt is not None:
                self._dispatch(nxt)

    def status(self) -> dict[str, Any]:
        with self._lock:
            peers = [p.to_dict() for p in self._peers.values()]
            stats = dict(self.stats)
        local_stats: dict[str, Any] = {}
        try:
            local_stats = self.local.stats()
        except Exception:  # noqa: BLE001
            local_stats = {}
        try:
            host_capacity = _lanes_truth().host_cpu_capacity()
        except Exception:  # noqa: BLE001 - status never raises
            host_capacity = {}
        return {"borrowing_available": bool(peers), "peers": peers,
                "borrow_threshold": self.borrow_threshold,
                "always_borrow": self.always_borrow,
                "stats": stats, "ledger_hits": self.ledger.hits,
                "host_capacity": host_capacity,
                "local": local_stats}

    def close_peers(self) -> None:
        """Close peer resources (process pools) this farm borrowed."""
        with self._lock:
            peers = list(self._peers.values())
        for peer in peers:
            if peer.close is not None:
                try:
                    peer.close()
                except Exception:  # noqa: BLE001 - teardown
                    pass


def process_pool_peer(name: str = "process-pool", *,
                      max_workers: int | None = None) -> PeerCapacity:
    """Borrow a local process pool: real CPU beyond the GIL.

    ``fn`` must be picklable (module-level).  The pool is created
    lazily on first borrow so an idle farm spawns no processes.
    Default width: effective CPUs minus the owner reserve — real
    capacity accounting, not a guessed 2."""
    if max_workers is None:
        try:
            max_workers = _lanes_truth().host_cpu_capacity()[
                "cpu_pool_workers"]
        except Exception:  # noqa: BLE001
            max_workers = 2
    pool: dict[str, Any] = {}

    def runner(fn, args, kwargs, token):
        if "pool" not in pool:
            from concurrent.futures import ProcessPoolExecutor
            pool["pool"] = ProcessPoolExecutor(
                max_workers=max(1, int(max_workers)))
            pool["pool"].work_kind = "cpu"  # type: ignore[attr-defined]
        try:
            return pool["pool"].submit(fn, *args, **kwargs).result()
        except Exception as exc:
            # A broken pool means the job may not have started; only
            # claim PeerDown for pool-level breakage.
            if type(exc).__name__ in ("BrokenProcessPool",):
                pool.pop("pool", None)
                raise PeerDown(str(exc)) from exc
            raise

    def _close() -> None:
        existing = pool.pop("pool", None)
        if existing is not None:
            existing.shutdown(wait=False, cancel_futures=True)

    return PeerCapacity(name=name, runner=runner,
                        max_concurrent=max(1, int(max_workers)),
                        kind="process-pool", close=_close)


def remote_farm_peer(farm: RemoteFarm, name: str = "mesh-peers", *,
                     require: frozenset[str] | set[str] | None = None,
                     max_concurrent: int = 4) -> PeerCapacity:
    """Borrow mesh-peer capacity through an existing RemoteFarm.

    The RemoteFarm's workers are the mesh peers/shards (hub-envelope
    runners included); this adapter only translates its
    RemoteResult routing into BorrowFarm's runner contract.  A
    remote failure with no local fallback inside RemoteFarm raises
    PeerDown only when RemoteFarm reports the worker never ran it;
    otherwise the error is ambiguous and BorrowFarm's idempotency
    rules decide."""
    def runner(fn, args, kwargs, token):
        outcome = farm.submit(fn, *args, require=require,
                              **kwargs).result()
        if outcome.error:
            if "unregistered" in outcome.error:
                raise PeerDown(outcome.error)
            raise RuntimeError(
                f"remote worker {outcome.worker}: {outcome.error}")
        return outcome.result

    return PeerCapacity(name=name, runner=runner,
                        max_concurrent=max(1, int(max_concurrent)),
                        kind="mesh-shard")
