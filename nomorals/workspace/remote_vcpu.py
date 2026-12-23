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
    "CAPABILITY_CPU",
    "CAPABILITY_GPU",
    "CAPABILITY_IO",
    "CAPABILITY_TRAIN",
]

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
            import os
            local_n = max(4, min(32, (os.cpu_count() or 4) * 2))
        self.local_workers = local_n
        self._local_pool = ThreadPoolExecutor(
            max_workers=local_n,
            thread_name_prefix="remote-farm-local")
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
               prefer_gpu: bool = False, **kwargs: Any) -> "Future[RemoteResult]":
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
