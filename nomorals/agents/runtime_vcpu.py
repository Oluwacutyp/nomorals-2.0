"""Agents runtime pointed at the VCPU farm (Tier 0 wiring).

:mod:`nomorals.agents.runtime.HybridExecutor` never imported the VCPU
farm — it sized its own pools from ``os.cpu_count()`` (currently
``max(2, cpu - 1)`` for processes; the old ``max(1, cpu // 2)`` formula
the task brief cites was already replaced). This adapter is the bridge:
agent work submitted here runs on :class:`nomorals.workspace.Workspace`
(the VirtualCPU farm) with affinity-aware dispatch, pause/resume, and
worker counts taken from the detected environment profile's envelope —
never from a raw ``cpu // 2`` guess.

Fallback is honest, never fake: when the farm cannot be built (import
failure, construction error), the adapter runs on a local
:class:`~concurrent.futures.ThreadPoolExecutor`, reports
``using_farm == False`` with the real reason, and never claims farm
semantics (pause/resume report unsupported on the fallback path).
"""

from __future__ import annotations

import concurrent.futures as cf
import threading
import time
from typing import Any, Callable

from ..core.logging_setup import get_logger
from ..core.profile import resolve_profile
from ..tier0_rollback import record_promotion
from ..workspace.vcpu import KINDS

__all__ = ["RuntimeVCPUAdapter", "register_promotion", "promotion_active",
           "IdleWorkRegistry", "file_index_idle", "module_warm_idle",
           "batch_idle", "host_truth"]


def host_truth() -> dict[str, Any]:
    """Actual host vCPU capacity + provenance (wave 17).

    Lanes/vcores are concurrency and fairness, not compute; this is
    the real machine: effective CPUs (affinity/cgroup/cpuset),
    owner reserve, process-pool width."""
    from ..core.lanes import host_cpu_capacity
    return host_cpu_capacity()

_log = get_logger(__name__)

PROMOTION_NAME = "runtime_vcpu"

_promotion_active = False


def promotion_active() -> bool:
    """True while the runtime→VCPU promotion is active (not rolled back)."""
    return _promotion_active


def register_promotion() -> None:
    """Record this wiring in the Tier 0 rollback registry."""
    global _promotion_active
    _promotion_active = True

    def _rollback() -> None:
        global _promotion_active
        _promotion_active = False

    record_promotion(
        PROMOTION_NAME, _rollback,
        description="agents runtime submits to the VCPU farm (Workspace)",
        metadata={"module": __name__},
    )


class RuntimeVCPUAdapter:
    """Submit agent work to the VCPU farm, honouring the profile envelope."""

    def __init__(
        self,
        *,
        profile: str = "",
        max_workers: int | None = None,
        farm: Any | None = None,
        farm_factory: Callable[..., Any] | None = None,
        autoscale: bool = False,
        physical_threads: int | None = None,
        borrow_peers: list[Any] | None = None,
        always_borrow: bool = False,
        shared_farm: bool | None = None,
    ) -> None:
        """Build the adapter.

        ``profile`` pins an environment profile (``"termux"``, ``"pc"``,
        ...; ``""`` auto-detects). ``max_workers`` caps the farm size and
        is clamped into the profile envelope — a Termux envelope caps at
        3 VCPUs no matter what is requested. ``farm`` injects an
        already-built Workspace (the adapter does not shut it down);
        ``farm_factory`` overrides how a farm is built (test seam — a
        factory that raises exercises the honest fallback path).
        """
        self.profile = resolve_profile(profile)
        envelope_max = self.profile.max_vcpus
        envelope_min = self.profile.min_vcpus
        if max_workers is None:
            effective = self.profile.target_vcpus
        else:
            effective = max(envelope_min, min(int(max_workers), envelope_max))
        self.max_workers = effective
        self.envelope = (
            envelope_min, self.profile.target_vcpus, envelope_max)
        self._owns_farm = farm is None
        self._closed = False
        self._fallback_paused = False
        self._lock = threading.Lock()
        self.stats = {"submitted": 0, "farm_tasks": 0, "fallback_tasks": 0}

        self._farm: Any = None
        self._fallback: cf.ThreadPoolExecutor | None = None
        self.fallback_reason = ""
        if farm is not None:
            self._farm = farm
        else:
            self._farm = self._build_farm(farm_factory, effective)
        if self._farm is None:
            # Stdlib fallback door: arbitrary fn, honest unknown.
            # Declared cpu/blocking still routes via BorrowFarm in
            # submit() before ever reaching this pool.
            self._fallback_work_kind = "unknown"
            self._fallback = cf.ThreadPoolExecutor(
                max_workers=max(1, effective),
                thread_name_prefix="nm-runtime-vcpu-fallback",
            )
            _log.warning(
                "RuntimeVCPUAdapter: VCPU farm unavailable (%s); "
                "using local thread-pool fallback — NOT the farm",
                self.fallback_reason or "unknown")
        # Virtual CPU farm: many virtual cores (per group/department/
        # command) time-sliced onto few physical threads, owner lane
        # reserved, idle work filling otherwise-idle slices, peer /
        # process capacity borrowed when saturated.  Wave 16: this
        # is the *shared* department farm by default — the same
        # virtual cores department pools ride — so groups,
        # departments, commands and labelled idle work feed one
        # farm and one utilization dashboard instead of fragmenting
        # across private farms that each sit idle.  An explicit
        # ``physical_threads`` (tiny-host simulation / pinned
        # width) or ``shared_farm=False`` builds a private farm
        # inside the profile envelope instead.
        from ..core.lanes import VirtualCPUFarm, get_shared_farm
        from ..workspace.remote_vcpu import BorrowFarm
        physical = (max(1, min(int(physical_threads), envelope_max))
                    if physical_threads else max(1, min(effective, 4)))
        self.shared_farm = (physical_threads is None
                            if shared_farm is None else bool(shared_farm))
        if self.shared_farm:
            self.virtual_farm = get_shared_farm(
                physical_threads=physical)
        else:
            self.virtual_farm = VirtualCPUFarm(
                physical_threads=physical)
        self.borrow_farm = BorrowFarm(
            self.virtual_farm, peers=list(borrow_peers or []),
            always_borrow=always_borrow)
        # Wave19: declared-cpu routing may borrow mesh capacity;
        # decline honestly when no peer is provisioned.
        try:
            from ..core.lanes import register_mesh_borrower
            _bf = self.borrow_farm
            def _mesh_borrower(fn, args, kwargs, meta, _bf=_bf):
                if not _bf.borrowing_available:
                    return None
                return _bf.submit(fn, *args, **kwargs)
            register_mesh_borrower(_mesh_borrower)
        except Exception:  # noqa: BLE001 seam optional
            pass
        self.idle_registry = IdleWorkRegistry(self.virtual_farm)

    def _build_farm(
        self,
        farm_factory: Callable[..., Any] | None,
        effective: int,
    ) -> Any | None:
        try:
            if farm_factory is not None:
                return farm_factory(
                    profile=self.profile.kind,
                    vcpus=effective,
                    min_vcpus=effective,
                    max_vcpus=effective,
                    autoscale=False,
                )
            from ..workspace.workspace import Workspace
            return Workspace(
                profile=self.profile.kind,
                vcpus=effective,
                min_vcpus=effective,
                max_vcpus=effective,
                autoscale=False,
            )
        except Exception as exc:  # noqa: BLE001 - fallback, never die
            self.fallback_reason = f"{type(exc).__name__}: {exc}"
            return None

    # ── identity ─────────────────────────────────────────────────────────────
    @property
    def using_farm(self) -> bool:
        """True only when submissions really run on the VCPU farm."""
        return self._farm is not None

    @property
    def backend(self) -> str:
        return "vcpu-farm" if self.using_farm else "thread-pool-fallback"

    @property
    def worker_count(self) -> int:
        """Live workers, always within the profile envelope."""
        if self._farm is not None:
            try:
                return len(self._farm.vcpus())
            except Exception:  # noqa: BLE001 - report, never raise
                return 0
        return max(1, self.max_workers)

    # ── submission ───────────────────────────────────────────────────────────
    def submit(
        self,
        fn: Callable[..., Any],
        *args: Any,
        affinity: str = "balanced",
        priority: int = 0,
        name: str = "",
        timeout: float = 0.0,
        vcpu: str = "",
        work_kind: str = "",
        **kwargs: Any,
    ) -> cf.Future:
        """Submit ``fn(*args, **kwargs)``. Returns a standard Future.

        ``affinity`` (``"io"`` | ``"cpu"`` | ``"balanced"``) steers the
        farm's dispatch; anything else raises — silently ignoring a bad
        affinity would misroute work. On the farm path the return is the
        VCPU's Future; on the fallback path a thread-pool Future.
        """
        if self._closed:
            raise RuntimeError("RuntimeVCPUAdapter is shut down")
        if affinity not in KINDS:
            raise ValueError(
                f"unknown affinity {affinity!r}; expected {KINDS}")
        # Wave 17: explicit cpu/blocking_native work routes by
        # physics (process pool / mesh / sacrificial process via
        # BorrowFarm), not onto lane threads that cannot scale it.
        # Explicit kind wins; otherwise the callable's own
        # declaration routes (wave 20: declared hot callables must
        # not need a per-call-site repeat to take effect).
        if not work_kind:
            from ..core.lanes import declared_work_kind
            work_kind = declared_work_kind(fn)
        if work_kind:
            from ..core.lanes import classify_work
            classification = classify_work(fn, explicit=work_kind)
            # Only off-lane physics borrows: io's route is the lane
            # itself (wave 19 root fix — explicit io must never be
            # shipped to a peer/sacrificial process).
            if classification["off_lane"]:
                with self._lock:
                    self.stats["submitted"] += 1
                    self.stats["farm_tasks"] += 1
                return self.borrow_farm.submit(
                    fn, *args, work_kind=work_kind,
                    timeout_s=timeout or 30.0,
                    label=name or getattr(fn, "__name__", ""),
                    **kwargs)
        if work_kind == "io" and affinity == "balanced":
            affinity = "io"  # lane physics hint for the farm picker
        with self._lock:
            self.stats["submitted"] += 1
        if self._farm is not None:
            _, future = self._farm.submit(
                fn, *args, affinity=affinity, priority=priority,
                vcpu=vcpu, name=name or getattr(fn, "__name__", ""),
                timeout=timeout, **kwargs,
            )
            with self._lock:
                self.stats["farm_tasks"] += 1
            return future
        assert self._fallback is not None  # noqa: S101 - set in __init__
        future = self._fallback.submit(fn, *args, **kwargs)
        with self._lock:
            self.stats["fallback_tasks"] += 1
        return future

    def submit_named(
        self,
        fn: Callable[..., Any],
        *args: Any,
        **kwargs: Any,
    ) -> tuple[str, cf.Future]:
        """Like :meth:`submit` but also returns the VCPU that took the work.

        On the fallback path the name is ``"fallback"`` — never a fake
        VCPU name.
        """
        if self._farm is not None:
            # Reuse submit() for validation/stats, then find the VCPU by
            # re-dispatching is wasteful — so dispatch directly here.
            affinity = kwargs.pop("affinity", "balanced")
            priority = kwargs.pop("priority", 0)
            name = kwargs.pop("name", "")
            timeout = kwargs.pop("timeout", 0.0)
            vcpu = kwargs.pop("vcpu", "")
            work_kind = kwargs.pop("work_kind", "")
            if affinity not in KINDS:
                raise ValueError(
                    f"unknown affinity {affinity!r}; expected {KINDS}")
            if not work_kind:
                from ..core.lanes import declared_work_kind
                work_kind = declared_work_kind(fn)
            if work_kind in ("cpu", "blocking_native",
                             "blocking", "native", "ffi"):
                # Off-lane physics has no VCPU name; say so honestly
                # instead of faking one.
                return "routed", self.submit(
                    fn, *args, affinity=affinity, priority=priority,
                    name=name, timeout=timeout, vcpu=vcpu,
                    work_kind=work_kind, **kwargs)
            if work_kind == "io" and affinity == "balanced":
                affinity = "io"
            with self._lock:
                self.stats["submitted"] += 1
                self.stats["farm_tasks"] += 1
            vcpu_name, future = self._farm.submit(
                fn, *args, affinity=affinity, priority=priority,
                vcpu=vcpu, name=name or getattr(fn, "__name__", ""),
                timeout=timeout, **kwargs,
            )
            return vcpu_name, future
        return "fallback", self.submit(fn, *args, **kwargs)

    def map(
        self,
        fn: Callable[[Any], Any],
        items: list[Any],
        *,
        affinity: str = "balanced",
        priority: int = 0,
        work_kind: str = "",
    ) -> list[cf.Future]:
        """Submit ``fn(x)`` for every item. Returns Futures in order.

        ``work_kind=`` declares the batch's physics (io/cpu/
        blocking_native/unknown); empty uses the callable's own
        declaration, else honest unknown."""
        return [self.submit(fn, x, affinity=affinity,
                            priority=priority, work_kind=work_kind)
                for x in items]


    # ── virtual farm consumers (groups / departments / commands) ────────
    def submit_virtual(self, fn: Callable[..., Any], *args: Any,
                       group: str = "", department: str = "",
                       command: str = "", vcore: str = "",
                       priority: int = 10, key: str | None = None,
                       label: str = "", borrow: bool | None = None,
                       idempotent: bool = False,
                       idempotency_key: str = "",
                       work_kind: str = "", timeout_s: float = 30.0,
                       **kwargs: Any) -> cf.Future:
        """Run work on its own virtual core, borrowing peer/process
        capacity transparently when the local farm saturates.
        Explicit ``work_kind`` routes by physics: cpu -> process/
        mesh, blocking_native -> sacrificial process, io -> lanes."""
        return self.borrow_farm.submit(
            fn, *args, vcore=vcore, group=group, department=department,
            command=command, priority=priority, key=key, label=label,
            borrow=borrow, idempotent=idempotent,
            idempotency_key=idempotency_key, work_kind=work_kind,
            timeout_s=timeout_s, **kwargs)

    def submit_group(self, fn: Callable[..., Any], *args: Any,
                     group: str, key: str | None = None,
                     **kwargs: Any) -> cf.Future:
        """One virtual core per group; per-key FIFO inside the group."""
        return self.submit_virtual(fn, *args, group=group,
                                   key=key or f"group:{group}", **kwargs)

    def submit_department(self, fn: Callable[..., Any], *args: Any,
                          department: str, **kwargs: Any) -> cf.Future:
        return self.submit_virtual(fn, *args, department=department,
                                   **kwargs)

    def submit_command(self, fn: Callable[..., Any], *args: Any,
                       command: str, owner: bool = False,
                       **kwargs: Any) -> cf.Future:
        if owner:
            return self.virtual_farm.submit_owner(
                fn, *args, label=f"cmd:{command}", **kwargs)
        return self.submit_virtual(fn, *args, command=command, **kwargs)

    def submit_owner(self, fn: Callable[..., Any], *args: Any,
                     **kwargs: Any) -> cf.Future:
        """Owner lane: reserved, unlimited, never borrowed, never queued
        behind farm/background/idle work."""
        return self.virtual_farm.submit_owner(fn, *args, **kwargs)

    def submit_idle(self, work: Any, *args: Any, category: str,
                    label: str = "", **kwargs: Any) -> cf.Future:
        """Labelled useful idle work; yields instantly to real work."""
        return self.virtual_farm.submit_idle(
            work, *args, category=category, label=label, **kwargs)

    def thread_pool(self, max_workers: int | None = None,
                    thread_name_prefix: str = "", **kwargs: Any) -> Any:
        """A drop-in ThreadPoolExecutor riding this farm.

        Returns a ``FarmThreadPoolExecutor`` (stdlib
        ``concurrent.futures.Executor`` surface: submit / map /
        shutdown(wait, cancel_futures) / context manager) bound to
        this adapter's virtual farm — the on-ramp for the ~190 raw
        ThreadPoolExecutor sites instead of private threads.
        ``farm=False`` in kwargs opts back out to private threads;
        owner/interactive prefixes take the reserved owner lane."""
        from ..core.farm_executor import FarmThreadPoolExecutor
        kwargs.setdefault("farm", self.virtual_farm)
        # Generic door: honest unknown unless the department
        # declares its pool physics (work_kind="io"/"cpu"/...).
        kwargs.setdefault("work_kind", "unknown")
        return FarmThreadPoolExecutor(
            max_workers=max_workers,
            thread_name_prefix=thread_name_prefix, **kwargs)

    def department_pool(self, department: str, **kwargs: Any) -> Any:
        """A department lane pool riding this farm.

        Returns a ``PriorityLaneExecutor`` adapter (cap / reserve /
        per-key FIFO / aging / backpressure preserved, no private
        threads) bound to this adapter's virtual farm — the
        on-ramp departments use instead of spawning their own
        pool threads.  ``farm=False`` in kwargs opts the
        department back out to private threads."""
        from ..core.lanes import PriorityLaneExecutor
        kwargs.setdefault("farm", self.virtual_farm)
        kwargs.setdefault("work_kind", "unknown")
        return PriorityLaneExecutor(department=department, **kwargs)

    def register_default_idle_jobs(
            self, *, root: str = "",
            modules: list[str] | None = None,
            interval_s: float = 300.0) -> list[str]:
        """Register labelled useful idle work and start filling
        idle slices: periodic file indexing of ``root`` (change
        detection / search warm-up) and module cache-warming so
        first commands don't pay import latency.  Wave 17: the
        partner runtime starts this in production by default;
        ``NM_IDLE_WORK=off`` is the owner opt-out and
        ``NM_IDLE_INTERVAL_S`` pins the period.  Idle work is real
        work with a product, never busywork.  Returns job names."""
        import os
        if os.environ.get("NM_IDLE_WORK", "").strip().lower() in (
                "0", "off", "no", "false", "none"):
            return []
        env_interval = os.environ.get(
            "NM_IDLE_INTERVAL_S", "").strip()
        if env_interval:
            try:
                interval_s = max(1.0, float(env_interval))
            except ValueError:
                pass
        names = []
        if root:
            self.idle_registry.register(
                "file-index", category="indexing",
                factory=lambda: file_index_idle(root),
                interval_s=interval_s, label=f"index:{root}")
            names.append("file-index")
        if modules:
            self.idle_registry.register(
                "module-warm", category="cache_warming",
                factory=lambda: module_warm_idle(list(modules)),
                interval_s=interval_s, label="warm:departments")
            names.append("module-warm")
        if names:
            self.idle_registry.start()
        return names

    def utilization(self) -> dict[str, Any]:
        return self.virtual_farm.utilization()

    def attach_to_context(self, context: Any) -> Any:
        """Publish the farm where surfaces look for it (cmdline
        ``nm workspace vcpu`` dashboard, tools, departments)."""
        for attr, value in (("virtual_farm", self.virtual_farm),
                            ("borrow_farm", self.borrow_farm),
                            ("idle_registry", self.idle_registry),
                            ("runtime_vcpu_adapter", self)):
            try:
                setattr(context, attr, value)
            except Exception:  # noqa: BLE001 - best-effort publish
                pass
        return context

    # ── pause / resume ───────────────────────────────────────────────────────
    def pause(self) -> int:
        """Pause every farm VCPU (queues keep accepting work).

        Returns how many VCPUs paused. On the fallback path pausing is
        unsupported — returns 0 and records the flag; submissions keep
        running rather than silently queueing forever.
        """
        if self._farm is not None:
            return int(self._farm.pause_all())
        self._fallback_paused = True
        return 0

    def resume(self) -> int:
        """Resume every farm VCPU. Returns how many resumed."""
        if self._farm is not None:
            return int(self._farm.resume_all())
        self._fallback_paused = False
        return 0

    def pause_vcpu(self, name: str) -> bool:
        """Pause one VCPU by name. False when unknown or on fallback."""
        if self._farm is None:
            return False
        vcpu = self._farm.get(name)
        if vcpu is None:
            return False
        vcpu.pause()
        return True

    def resume_vcpu(self, name: str) -> bool:
        """Resume one VCPU by name. False when unknown or on fallback."""
        if self._farm is None:
            return False
        vcpu = self._farm.get(name)
        if vcpu is None:
            return False
        vcpu.resume()
        return True

    # ── lifecycle / reporting ────────────────────────────────────────────────
    def status(self) -> dict[str, Any]:
        farm_status: dict[str, Any] = {}
        if self._farm is not None:
            try:
                farm_status = self._farm.status()
            except Exception:  # noqa: BLE001 - report, never raise
                farm_status = {"error": "farm status unavailable"}
        utilization = self.virtual_farm.utilization()
        return {
            "backend": self.backend,
            "using_farm": self.using_farm,
            "profile": self.profile.kind,
            "envelope": {
                "min": self.envelope[0],
                "target": self.envelope[1],
                "max": self.envelope[2],
            },
            "max_workers": self.max_workers,
            "worker_count": self.worker_count,
            "fallback_reason": self.fallback_reason or None,
            "fallback_paused": self._fallback_paused,
            "stats": dict(self.stats),
            "farm": farm_status,
            "virtual_farm": self.virtual_farm.stats(),
            "borrow": {k: v for k, v in self.borrow_farm.status().items()
                       if k != "local"},
            "idle_work": self.idle_registry.status(),
            "utilization": utilization,
            "host_truth": host_truth(),
            "status_text": utilization["status_text"],
            "shared_farm": self.shared_farm,
            "department_pools": _department_pool_stats(),
            "thread_pools": _thread_pool_stats(),
        }

    def shutdown(self, *, wait: bool = True) -> None:
        """Shut down. Only stops a farm this adapter owns (built itself);
        an injected farm is left running — its owner manages it."""
        if self._closed:
            return
        self._closed = True
        if self._farm is not None and self._owns_farm:
            try:
                for vcpu in self._farm.vcpus():
                    vcpu.stop(drain=True, timeout=5.0)
            except Exception:  # noqa: BLE001 - shutdown never raises
                _log.debug("farm shutdown error", exc_info=True)
        if self._fallback is not None:
            self._fallback.shutdown(wait=wait)
        try:
            self.idle_registry.stop()
            if self.shared_farm:
                # Department pools may still ride the shared farm;
                # drop our lease, never shut it under them.
                from ..core.lanes import release_shared_farm
                release_shared_farm()
            else:
                self.virtual_farm.shutdown(wait=wait)
        except Exception:  # noqa: BLE001 - shutdown never raises
            _log.debug("virtual farm shutdown error", exc_info=True)

    def __enter__(self) -> "RuntimeVCPUAdapter":
        return self

    def __exit__(self, *exc: object) -> None:
        self.shutdown()


def _department_pool_stats() -> dict[str, Any]:
    try:
        from ..core.lanes import department_pool_stats
        return department_pool_stats()
    except Exception:  # noqa: BLE001 - status never raises
        return {"error": "department pool stats unavailable"}


def _thread_pool_stats() -> dict[str, Any]:
    try:
        from ..core.farm_executor import farm_thread_pool_stats
        return farm_thread_pool_stats()
    except Exception:  # noqa: BLE001 - status never raises
        return {"error": "thread pool stats unavailable"}


register_promotion()


# ── Idle work: why the farm was idle, and what fills it usefully ────
# Audit (wave 15): the only production consumer submitting to the
# Workspace VCPU farm was chat turns via ConversationRouter
# (workspace/spawn.py Workspace.submit, default-on NM_VCPU_ROUTER) —
# bursty work with idle gaps between messages.  RuntimeVCPUAdapter
# and RemoteFarm had no production submitters; departments ran 132
# private PriorityLaneExecutor pools and the tree constructs ~190
# ThreadPoolExecutors, all bypassing the farm.  So cores sat idle
# not because capacity is useless but because nothing fed them
# between turns.  Wave 16: department pools ride the shared farm
# by default (core.lanes adapter), so real department work feeds
# the cores; the registry below fills the remaining idle slices:
# departments register labelled, cooperative, preemptible idle jobs
# (prefetch / indexing / evals / learning / cache warming /
# speculative department work).  They run only in otherwise-idle
# slices, yield instantly to owner/standard work, and every run is
# accounted by category — utilization earned by useful work only,
# never busywork for metrics.  Wave 17: that accounting is lane
# occupancy (synthetic); actual host vCPU use is measured separately
# (host_cpu_utilization / process_cpu_cores) and idle work admits
# only into measured headroom under a ceiling, never toward 100%.


class IdleWorkRegistry:
    """Labelled idle jobs filling otherwise-idle farm slices."""

    def __init__(self, farm: Any) -> None:
        self.farm = farm
        self._jobs: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._ticker: threading.Thread | None = None
        self.pressure_skips = 0
        self.last_headroom: dict[str, Any] = {}
        self._pressure_since: float | None = None

    def register(self, name: str, *, category: str,
                 factory: Callable[[], Any], interval_s: float = 0.0,
                 label: str = "") -> None:
        """Register idle work.  ``factory()`` returns a generator;
        ``interval_s>0`` re-runs it periodically while the farm has
        no real work pending.  Category must be a useful-work label."""
        from ..core.lanes import IDLE_CATEGORIES
        if category not in IDLE_CATEGORIES:
            raise ValueError(
                f"idle category {category!r} not in {IDLE_CATEGORIES}")
        with self._lock:
            self._jobs[str(name)] = {
                "name": str(name), "category": category,
                "factory": factory, "interval_s": float(interval_s),
                "label": label or str(name), "runs": 0, "completed": 0,
                "failed": 0, "last_result": None, "last_error": "",
                "last_run_at": 0.0, "running": False}

    def run_once(self, name: str) -> cf.Future:
        with self._lock:
            job = self._jobs[name]
            job["runs"] += 1
            job["running"] = True
            job["last_run_at"] = time.monotonic()
            factory, category, label = (job["factory"], job["category"],
                                        job["label"])
        future = self.farm.submit_idle(factory, category=category,
                                       label=label)

        def _done(f: cf.Future) -> None:
            with self._lock:
                job["running"] = False
                try:
                    job["last_result"] = f.result()
                    job["completed"] += 1
                except BaseException as exc:  # noqa: BLE001
                    job["failed"] += 1
                    job["last_error"] = f"{type(exc).__name__}: {exc}"

        future.add_done_callback(_done)
        return future

    @property
    def ticker_alive(self) -> bool:
        return self._ticker is not None and self._ticker.is_alive()

    def start(self, tick_s: float = 1.0) -> bool:
        """Periodic idle filling: due jobs run only when no real
        (non-idle) work is pending — idle work never competes.
        Idempotent; returns True when a ticker is running."""
        if self.ticker_alive:
            return True
        self._stop.clear()

        def _tick() -> None:
            while not self._stop.wait(max(0.05, float(tick_s))):
                try:
                    if self.farm.pending_count(include_idle=False) > 0:
                        continue
                    # Wave 17: idle work fills measured headroom
                    # only — stop on host load/steal/PSI pressure,
                    # never target 100%, owner reserve intact.  The
                    # farm gate also bounds deferral (anti-starve).
                    headroom_fn = getattr(
                        self.farm, "idle_headroom_now", None)
                    if headroom_fn is not None:
                        headroom = headroom_fn()
                        self.last_headroom = headroom
                        if not headroom.get("admitted"):
                            # Delay starting under pressure, bounded:
                            # after 5s of pressure the farm gate
                            # (start-deferral + trickle width) is the
                            # authority, so useful work never starves.
                            if self._pressure_since is None:
                                self._pressure_since = time.monotonic()
                            if time.monotonic() - \
                                    self._pressure_since < 5.0:
                                self.pressure_skips += 1
                                continue
                        else:
                            self._pressure_since = None
                except Exception:  # noqa: BLE001
                    continue
                now = time.monotonic()
                with self._lock:
                    due = [name for name, job in self._jobs.items()
                           if job["interval_s"] > 0
                           and not job["running"]
                           and now - job["last_run_at"]
                           >= job["interval_s"]]
                for name in due:
                    try:
                        self.run_once(name)
                    except Exception:  # noqa: BLE001 - keep ticking
                        _log.debug("idle job %s failed to start", name,
                                   exc_info=True)

        self._ticker = threading.Thread(target=_tick, daemon=True,
                                        name="nm-idle-registry")
        self._ticker.start()
        return True

    def stop(self, wait: bool = True) -> None:
        """Stop the ticker cleanly (joined, not abandoned).

        In-flight idle slices are cooperative and preemptible;
        they finish or yield on the farm — stopping the ticker
        only stops *starting* new idle runs, it never kills work
        mid-slice."""
        self._stop.set()
        ticker, self._ticker = self._ticker, None
        if wait and ticker is not None \
                and ticker is not threading.current_thread():
            ticker.join(timeout=5.0)

    def status(self) -> dict[str, Any]:
        with self._lock:
            jobs = [{k: v for k, v in job.items() if k != "factory"}
                    for job in self._jobs.values()]
        return {"jobs": jobs,
                "registered": len(jobs),
                "ticker_alive": self.ticker_alive,
                "pressure_skips": self.pressure_skips,
                "last_headroom": self.last_headroom,
                "utilization": self.farm.utilization()}


def file_index_idle(root: str, index: dict[str, Any] | None = None,
                    *, max_files: int = 10000,
                    hash_bytes: int = 65536) -> Any:
    """Indexing idle job: walk ``root``, record size+hash per file.

    Cooperative — yields after every file, so owner/standard work
    preempts between files.  Real work: the index dict is the
    product (change detection / search warm-up), counts returned."""
    import hashlib
    import os
    store = index if index is not None else {}

    def _gen():
        seen = 0
        for dirpath, _dirs, files in os.walk(root):
            for name in sorted(files):
                if seen >= max_files:
                    return {"indexed": seen, "root": root,
                            "truncated": True}
                path = os.path.join(dirpath, name)
                try:
                    with open(path, "rb") as fh:
                        digest = hashlib.sha256(
                            fh.read(hash_bytes)).hexdigest()[:16]
                    store[path] = {"size": os.path.getsize(path),
                                   "hash": digest}
                except OSError:
                    continue
                seen += 1
                yield seen
        return {"indexed": seen, "root": root, "truncated": False}

    return _gen()


def module_warm_idle(modules: list[str]) -> Any:
    """Cache-warming idle job: pre-import department modules so the
    first real command does not pay import latency.  Yields per
    module; failures are reported, never hidden."""
    import importlib

    def _gen():
        warmed, failed = [], []
        for name in modules:
            try:
                importlib.import_module(name)
                warmed.append(name)
            except Exception as exc:  # noqa: BLE001 - reported
                failed.append(f"{name}: {type(exc).__name__}")
            yield len(warmed)
        return {"warmed": warmed, "failed": failed}

    return _gen()


def batch_idle(items: list[Any], fn: Callable[[Any], Any]) -> Any:
    """Generic labelled batch: evals, learning updates, prefetch,
    speculative department work — one item per slice, results
    collected.  The caller labels the category at registration;
    this only provides the cooperative shape."""
    def _gen():
        results = []
        for item in items:
            results.append(fn(item))
            yield len(results)
        return results

    return _gen()
