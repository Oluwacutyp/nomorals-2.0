"""The Workspace (wave 84): the machine's virtual CPU farm.

The Workspace owns the set of Virtual CPUs the system runs on:

* **profile-aware sizing** — the count comes from the detected
  environment (termux / mobile / pc / vps / workstation / embedded)
  and its min/target/max envelope, overridable by config;
* **smart dispatch** — every submit is assigned to the best available
  VCPU by a composite score (kind affinity, smoothed busy fraction,
  queue pressure, even-wear tiebreak);
* **autoscaling** — a periodic tick grows the pool when the fleet
  runs hot (sustained high busy fraction, queue pressure) and shrinks
  it when the fleet idles, always staying inside the profile
  envelope and never killing a VCPU with live work (scale-down drains);
* **full observability** — :meth:`status` is the whole farm in one
  dict, and the workspace emits ``workspace.*`` events on the context
  bus so the main AI (and the watch loop) can see it live.

The Workspace is deliberately transport-agnostic: a task is any
callable; results come back as standard Futures, so the Orchestrator,
the mission runner, and any tool can submit work without knowing
which physical core will run it.
"""
from __future__ import annotations

import collections
import math
import os
import threading
import time
import weakref
from collections.abc import Callable, Iterable
from concurrent.futures import Future
from typing import Any

from ..core.limits import register_cap
from ..core.profile import EnvironmentProfile, resolve_profile
from .remote_vcpu import CAPABILITY_CPU, RemoteFarm, RemoteWorker
from .vcpu import KINDS, VcpuStatus, VirtualCPU

__all__ = ["Workspace"]

#: autoscale triggers (HPA-style: proportional, deadbanded, asymmetric)
_SCALE_UP_BUSY = 0.7      # fleet busy fraction that earns new cores
_SCALE_DOWN_BUSY = 0.1    # fleet busy fraction that loses one
_SCALE_DOWN_IDLE_S = 45.0  # must be near-idle this long before shrinking
_SCALE_TOLERANCE = 0.10    # deadband: |ratio - 1| <= tol → no action
#: rate limit: at most +2 cores per decision. Registered cap
#: (slice 30); 0 = no per-decision rate limit (scale to the desired
#: count in one step).
_SCALE_UP_MAX_STEP = register_cap(
    "NM_WORKSPACE_SCALE_UP_STEP", 2, area="workspace",
    what="most cores added in one autoscale decision (0 = unlimited)")
#: ... and -1 per decision (conservative shrink). Registered cap
#: (slice 30); 0 = no per-decision rate limit (shrink to the floor
#: in one step).
_SCALE_DOWN_MAX_STEP = register_cap(
    "NM_WORKSPACE_SCALE_DOWN_STEP", 1, area="workspace",
    what="most cores removed in one autoscale decision (0 = unlimited)")
_SCALE_UP_PRESSURE = 0.5   # queue pressure that earns new cores
_SCALE_DOWN_PRESSURE = 0.05


def scale_up_step() -> int:
    """Configured autoscale step up: ``NM_WORKSPACE_SCALE_UP_STEP``.

    0 = no per-decision rate limit. Read at the decision point so
    the setting takes effect without a restart.
    """
    try:
        return max(0, int(os.environ.get("NM_WORKSPACE_SCALE_UP_STEP",
                                         "2") or 0))
    except ValueError:
        return _SCALE_UP_MAX_STEP


def scale_down_step() -> int:
    """Configured autoscale step down: ``NM_WORKSPACE_SCALE_DOWN_STEP``.

    0 = no per-decision rate limit. Read at the decision point so
    the setting takes effect without a restart.
    """
    try:
        return max(0, int(os.environ.get("NM_WORKSPACE_SCALE_DOWN_STEP",
                                         "1") or 0))
    except ValueError:
        return _SCALE_DOWN_MAX_STEP


class Workspace:
    """The central execution farm."""

    def __init__(self, context: Any = None, *, profile: str = "",
                 vcpus: int = 0, min_vcpus: int = 0, max_vcpus: int = 0,
                 autoscale: bool = True, autoscale_interval: float = 30.0,
                 max_queue: int = 256, auto_start: bool = True,
                 memory_pressure: str = "") -> None:
        self.context = context
        self.profile = resolve_profile(profile)
        #: wave 86: profile-aware memory posture (aggressive|moderate|relaxed).
        #: "aggressive" (phones, tiny boxes) means the autoscaler grows more
        #: reluctantly and shrinks more readily — RAM is the scarcest thing.
        self.memory_pressure = str(memory_pressure or "").strip().lower()
        self.max_queue = max(1, int(max_queue))

        lo = min_vcpus or self.profile.min_vcpus
        hi = max_vcpus or self.profile.max_vcpus
        lo = max(1, min(lo, hi))
        target = vcpus if vcpus else self.profile.target_vcpus
        self.min_vcpus = lo
        self.max_vcpus = max(lo, hi)
        self.target_vcpus = max(lo, min(target, self.max_vcpus))

        self._vcpus: dict[str, VirtualCPU] = {}
        self._next_index = 0
        self._lock = threading.RLock()
        self._autoscale = bool(autoscale)
        self.autoscale_interval = max(5.0, float(autoscale_interval))
        self._last_scale = 0.0
        self._hot_since: float | None = None
        self._idle_since: float | None = None
        self.last_scale_reason = ""
        self.stats = {"scaled_up": 0, "scaled_down": 0,
                      "dispatched": 0, "dispatch_errors": 0,
                      "since": time.time()}
        self._thread: threading.Thread | None = None
        self._stop = False
        self._wake = threading.Event()
        #: recent scale decisions, newest last (observability)
        self._scale_history: collections.deque[dict[str, Any]] = \
            collections.deque(maxlen=32)
        #: (t, busy, pressure) samples for predictive scale-up
        self._metric_history: collections.deque[tuple[float, float, float]] = \
            collections.deque(maxlen=16)

        with self._lock:
            for _ in range(self.target_vcpus):
                self._spawn("balanced")
        if auto_start and self._autoscale:
            self._thread = threading.Thread(
                target=_autoscale_worker, args=(weakref.ref(self),),
                name="nm-workspace-autoscale", daemon=True)
            self._stop = False
            self._thread.start()

        #: Remote farm (phone / laptop / workstation / Kaggle GPU) —
        #: created lazily by :meth:`remote_farm`.  Until a worker is
        #: attached it is an empty farm with the local slot only.
        self._remote_farm: RemoteFarm | None = None

        #: Box farm (vCPU-spawn round, phase 1) — durable box registry
        #: + process pools + hub transport, created lazily by
        #: :meth:`box_farm`.  None until first use so a plain Workspace
        #: never pays for a box database it does not need.
        self._box_farm: Any = None
        self._box_registry: Any = None
        self._lazy_lock = threading.RLock()

    # ── box farm (vCPU spawning) ─────────────────────────────────────
    def box_registry(self, db: Any = None) -> Any:
        """The durable :class:`nomorals.workspace.spawn.BoxRegistry`.

        ``db`` wins; otherwise the context's database when it has one;
        otherwise a fresh in-memory database (registrations then do
        not survive a restart — pass a real db for durability)."""
        with self._lazy_lock:
            if self._box_registry is None:
                from .spawn import BoxRegistry
                if db is None:
                    db = getattr(self.context, "db", None) \
                        if self.context else None
                if db is None:
                    from ..storage.db import Database
                    db = Database(":memory:")
                self._box_registry = BoxRegistry(db)
            return self._box_registry

    def box_farm(self, db: Any = None, mesh_tasks: Any = None,
                 origin_node: str = "local") -> Any:
        """The :class:`nomorals.workspace.spawn.BoxFarm` over this
        workspace's remote farm: boxes, process pools, hub transport,
        shedding.  Created lazily and cached."""
        with self._lazy_lock:
            if self._box_farm is None:
                from .spawn import BoxFarm
                registry = self.box_registry(db)
                self._box_farm = BoxFarm(
                    registry, workspace=self,
                    mesh_tasks=mesh_tasks, origin_node=origin_node)
            return self._box_farm

    def attach_box(self, box_id: str, **kwargs: Any) -> dict[str, Any]:
        """Attach a registered box to the remote farm (see
        :meth:`nomorals.workspace.spawn.BoxFarm.attach_box`)."""
        return self.box_farm().attach_box(box_id, **kwargs)

    def detach_box(self, box_id: str) -> bool:
        """Detach a box (and shut down its local process pool)."""
        return self.box_farm().detach_box(box_id)

    def shed_box(self, box_id: str) -> dict[str, Any]:
        """A box went away: shed its conversations cleanly to other
        boxes (re-queue, never silently drop)."""
        return self.box_farm().shed_box(box_id)

    def box_status(self) -> dict[str, Any]:
        """Boxes + process pools + remote farm, in one dict."""
        return self.box_farm().status()

    def submit_envelope(self, envelope: Any, **kwargs: Any) -> Any:
        """Route a serializable :class:`TaskEnvelope` to a box."""
        return self.box_farm().submit_envelope(envelope, **kwargs)

    # ── remote farm ──────────────────────────────────────────────────
    def remote_farm(self) -> RemoteFarm:
        """The cross-machine farm (see :mod:`nomorals.workspace.remote_vcpu`).

        A worker executes through its ``runner`` callable; the default
        runner is a local thread pool, so a registered worker is a
        real isolated execution slot with its own load accounting
        even before a transport (SSH / mesh / HTTP) is injected.
        """
        with self._lazy_lock:
            if self._remote_farm is None:
                self._remote_farm = RemoteFarm()
            return self._remote_farm

    def attach_remote_worker(self, name: str, *, host: str = "local",
                             capabilities: Any = None, gpu: bool = False,
                             latency_ms: float = 0.0,
                             max_concurrent: int = 2,
                             runner: Any = None) -> dict[str, Any]:
        """Register a remote worker on the farm. ``capabilities`` is
        an iterable of cpu/gpu/io/train (default: cpu).  ``runner``,
        when given, is the transport callable ``(fn, args, kwargs)
        -> result`` that executes on the actual host; without one
        the worker runs in its own local thread pool."""
        caps = frozenset(str(c).strip().lower()
                         for c in (capabilities or (CAPABILITY_CPU,))
                         if str(c).strip())
        if not caps:
            caps = frozenset({CAPABILITY_CPU})
        worker = RemoteWorker(name=name, host=host, capabilities=caps,
                              gpu=bool(gpu), latency_ms=float(latency_ms),
                              max_concurrent=max(1, int(max_concurrent)))
        self.remote_farm().register(worker, runner=runner)
        return worker.to_dict()

    def detach_remote_worker(self, name: str) -> bool:
        """Remove a remote worker from the farm."""
        return self.remote_farm().unregister(name)

    def remote_status(self) -> dict[str, Any]:
        """The remote farm: workers, their routes, submit stats."""
        return self.remote_farm().to_dict()

    # ── VCPU management ──────────────────────────────────────────────────────
    def _spawn(self, kind: str) -> VirtualCPU:
        index = self._next_index
        self._next_index += 1
        vcpu = VirtualCPU(index, kind=kind, max_queue=self.max_queue)
        self._vcpus[vcpu.name] = vcpu
        self._emit("workspace.vcpu.started",
                   vcpu=vcpu.name, kind=kind, index=index)
        return vcpu

    def _retire(self, vcpu: VirtualCPU, *, drain: bool = True) -> None:
        vcpu.stop(drain=drain, timeout=5.0)
        with self._lock:
            self._vcpus.pop(vcpu.name, None)
        self._emit("workspace.vcpu.stopped", vcpu=vcpu.name)

    def vcpus(self) -> list[VirtualCPU]:
        with self._lock:
            return list(self._vcpus.values())

    def get(self, name: str) -> VirtualCPU | None:
        with self._lock:
            return self._vcpus.get(name)

    def scale_to(self, n: int, *, drain: bool = True,
                 reason: str = "", owner_override: bool = False) -> int:
        """Resize the farm to exactly n VCPUs.

        The profile envelope clamps *autoscaler* decisions; an
        explicit owner request (``owner_override=True``) lifts the
        envelope — the profile sizes scheduling, it never caps what
        the owner may ask for (capability invariant).

        Scale-down retires victims OUTSIDE the farm lock and in
        parallel: draining a victim can take seconds, and holding
        the lock (or retiring serially) made every dispatch/pick
        wait behind it — head-of-line blocking on the spine.
        Victims leave the registry first, so no new work is routed
        to a draining core.
        """
        n = max(1, int(n))
        if not owner_override:
            n = max(self.min_vcpus, min(n, self.max_vcpus))
        else:
            with self._lock:
                self.max_vcpus = max(self.max_vcpus, n)
                self.min_vcpus = min(self.min_vcpus, n)
        victims: list[VirtualCPU] = []
        with self._lock:
            current = len(self._vcpus)
            now = time.time()
            why = reason or f"scaled to {n} (requested)"
            if n > current:
                for _ in range(n - current):
                    self._spawn("balanced")
                self._last_scale = now
                self.last_scale_reason = why
                self.stats["scaled_up"] += n - current
                self._record_scale("up", n - current, why)
                return len(self._vcpus)
            if n == current:
                return current
            for _ in range(current - n):
                victim = self._least_loaded()
                if victim is None:
                    break
                # Unregister BEFORE draining: dispatch never picks a
                # retiring core, and the lock is free while it drains.
                self._vcpus.pop(victim.name, None)
                victims.append(victim)
            if victims:
                self._last_scale = now
                self.last_scale_reason = why
                self.stats["scaled_down"] += len(victims)
                self._record_scale("down", len(victims), why)
        if victims:
            threads = [threading.Thread(
                target=self._retire_detached, args=(v,),
                kwargs={"drain": drain}, daemon=True,
                name=f"nm-retire-{v.name}") for v in victims]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=10.0)
        with self._lock:
            return len(self._vcpus)

    def _retire_detached(self, vcpu: VirtualCPU, *,
                         drain: bool = True) -> None:
        """Stop an already-unregistered core (parallel scale-down)."""
        try:
            vcpu.stop(drain=drain, timeout=5.0)
        finally:
            self._emit("workspace.vcpu.stopped", vcpu=vcpu.name)

    def ensure_capacity(self, n: int, *, reason: str = "") -> int:
        """Grow the farm to at least ``n`` VCPUs, lifting the profile
        ceiling when the request exceeds it.

        The profile envelope (`max_vcpus`) sizes the farm for
        CPU-bound work. Chat turns are I/O-bound (they wait on the
        LLM), so a backlog of concurrent chats saturates the envelope
        long before the machine is busy — the chat router grows the
        farm through here when its queue is under pressure. The
        ceiling lift is bounded ONLY by the caller: the router
        applies ``NM_CHAT_FARM_MAX_VCPUS`` (0 = unlimited, the
        default). The farm's own autoscaler still reclaims idle cores
        afterwards, so a burst leaves no permanent footprint.
        Returns the current vCPU count.
        """
        n = max(1, int(n))
        with self._lock:
            current = len(self._vcpus)
            if n <= current:
                return current
        return self.scale_to(n, owner_override=True,
                             reason=reason or f"ensure capacity {n}")

    def scale_up(self, n: int = 1, *, reason: str = "") -> int:
        with self._lock:
            return self.scale_to(len(self._vcpus) + n,
                                 reason=reason or "scale up (requested)")

    def scale_down(self, n: int = 1, *, drain: bool = True,
                   reason: str = "") -> int:
        with self._lock:
            return self.scale_to(len(self._vcpus) - n, drain=drain,
                                 reason=reason or "scale down (requested)")

    def _record_scale(self, direction: str, n: int, reason: str) -> None:
        self._scale_history.append({
            "at": time.time(), "direction": direction, "n": n,
            "reason": reason, "vcpus": len(self._vcpus),
        })
        self._emit("workspace.scaled", direction=direction, n=n,
                   reason=reason, count=len(self._vcpus))

    def scale_history(self, limit: int = 10) -> list[dict[str, Any]]:
        """Recent scale decisions, newest last."""
        return list(self._scale_history)[-max(1, limit):]

    def kind_counts(self) -> dict[str, int]:
        """How many VCPUs of each kind are live."""
        counts: dict[str, int] = {}
        with self._lock:
            for v in self._vcpus.values():
                counts[v.kind] = counts.get(v.kind, 0) + 1
        return counts

    def ensure_kind(self, kind: str, n: int) -> dict[str, int]:
        """Dedicated lane: keep exactly ``n`` VCPUs of ``kind`` live.

        Celery-style queue routing needs somewhere to route *to* — this
        builds the io/cpu lanes the affinity scorer prefers.  Retires the
        least-loaded of the kind first; never breaches the farm envelope.
        """
        if kind not in KINDS:
            raise ValueError(f"unknown VCPU kind {kind!r}; expected {KINDS}")
        n = max(0, int(n))
        victims: list[VirtualCPU] = []
        with self._lock:
            of_kind = sorted(
                (v for v in self._vcpus.values() if v.kind == kind),
                key=lambda v: (v.load, v.stats["tasks_run"]))
            if len(of_kind) < n:
                room = self.max_vcpus - len(self._vcpus)
                # the farm envelope wins over the lane request
                for _ in range(min(n - len(of_kind), max(0, room))):
                    self._spawn(kind)
            elif len(of_kind) > n:
                for victim in of_kind[:len(of_kind) - n]:
                    if len(self._vcpus) <= self.min_vcpus:
                        break
                    self._vcpus.pop(victim.name, None)
                    victims.append(victim)
        # drain outside the farm lock (see scale_to)
        for victim in victims:
            self._retire_detached(victim, drain=True)
        return self.kind_counts()

    def pause_all(self) -> int:
        """Pause every live VCPU (queues keep accepting work)."""
        n = 0
        for v in self.vcpus():
            v.pause()
            n += 1
        return n

    def resume_all(self) -> int:
        n = 0
        for v in self.vcpus():
            v.resume()
            n += 1
        return n

    def add_vcpu(self, *, kind: str = "balanced", name: str = "") -> VirtualCPU:
        """Add one core of a specific kind (outside the auto envelope)."""
        with self._lock:
            if name and name in self._vcpus:
                raise ValueError(
                    f"VCPU name {name!r} already live — refusing to "
                    "overwrite (the overwritten core would leak, "
                    "still running but unreachable)")
            vcpu = self._spawn(kind)
            if name:
                self._vcpus.pop(vcpu.name, None)
                vcpu.name = name
                self._vcpus[name] = vcpu
            if len(self._vcpus) > self.max_vcpus:
                self.max_vcpus = len(self._vcpus)
            return vcpu

    def remove_vcpu(self, name: str, *, drain: bool = True) -> bool:
        with self._lock:
            vcpu = self._vcpus.get(name)
            if vcpu is None:
                return False
            if len(self._vcpus) <= self.min_vcpus:
                return False
            self._vcpus.pop(name, None)
        self._retire_detached(vcpu, drain=drain)
        return True

    def _least_loaded(self) -> VirtualCPU | None:
        candidates = [v for v in self._vcpus.values()
                      if v.status in (VcpuStatus.IDLE, VcpuStatus.BUSY,
                                      VcpuStatus.PAUSED)]
        if not candidates:
            return None
        return min(candidates, key=lambda v: (v.load, v.stats["tasks_run"]))

    # ── dispatch ─────────────────────────────────────────────────────────────
    def pick_vcpu(self, affinity: str = "balanced",
                  priority: int = 0) -> VirtualCPU:
        """The best core for this kind of work right now.

        Score (lower = better): load, kind-mismatch penalty, and a tiny
        even-wear term so cores age together.  Paused cores are only
        used as a last resort (their work will wait).
        """
        with self._lock:
            alive = [v for v in self._vcpus.values()
                     if v.status in (VcpuStatus.IDLE, VcpuStatus.BUSY)]
            if not alive:  # all paused or offline: use any non-offline
                alive = [v for v in self._vcpus.values()
                         if v.status != VcpuStatus.OFFLINE]
            if not alive:
                raise RuntimeError("workspace has no live VCPUs")

        def score(v: VirtualCPU) -> tuple:
            mismatch = 0.15 if v.kind != affinity and affinity in KINDS \
                else 0.0
            paused = 0.5 if v.status == VcpuStatus.PAUSED else 0.0
            wear = (v.stats["tasks_run"] % 1000) / 1000.0 * 0.01
            return (v.load + mismatch + paused + wear, v.index)

        return min(alive, key=score)

    def submit(self, fn: Callable[..., Any], *args: Any,
               affinity: str = "balanced", priority: int = 0,
               vcpu: str = "", name: str = "",
               timeout: float = 0.0,
               work_kind: str = "") -> tuple[str, Future]:
        """Assign work to the best core.  Returns ``(vcpu_name, future)``.

        ``affinity`` = "io" | "cpu" | "balanced" hints at the kind of
        work (a dedicated io/cpu core is preferred when free);
        ``vcpu`` pins a specific core by name (ops tooling);
        ``name`` labels the task; ``timeout`` is a soft per-task limit
        in seconds (see :meth:`VirtualCPU.submit`).

        Recovery: if the picked core refuses admission (queue full /
        went offline between pick and submit) the next-best core is
        tried — one saturated core never fails work the farm could
        run.  A pinned core is never silently rerouted.  Owner work
        (priority >= 10) is admitted past backpressure by the core
        itself (owner reserve), so it never waits behind a backlog.
        """
        if work_kind and affinity == "balanced":
            from ..core.lanes import normalize_work_kind
            kind = normalize_work_kind(work_kind)
            if kind in ("io", "cpu"):
                affinity = kind
        with self._lock:
            self.stats["dispatched"] += 1
        tried: set[str] = set()
        last_exc: Exception | None = None
        # pinned: exactly one attempt; unpinned: try each live core once
        attempts = 1 if vcpu else max(1, len(self.vcpus()))
        for _ in range(attempts):
            try:
                if vcpu:
                    target = self.get(vcpu)
                    if target is None:
                        raise RuntimeError(f"unknown VCPU {vcpu!r}")
                else:
                    target = self._pick_excluding(affinity, tried)
                tried.add(target.name)
                future = target.submit(
                    fn, *args, priority=priority, name=name,
                    timeout=timeout, work_kind=work_kind,
                    # Unpinned dispatch never blocks the caller behind
                    # one core's backpressure: bounded admission, then
                    # fail over to the next core (or grow, below).
                    admission_timeout=None if vcpu else 1.0)
                return target.name, future
            except Exception as exc:  # noqa: BLE001 - failover, then honest
                last_exc = exc
                if vcpu:
                    break
        # Every live core refused admission: grow the farm (inside
        # the envelope) and retry once — saturation is a scaling
        # signal, not a failure, while capacity remains.
        if not vcpu and len(self.vcpus()) < self.max_vcpus:
            try:
                self.scale_up(1, reason="dispatch saturation")
                target = self._pick_excluding(affinity, tried)
                future = target.submit(fn, *args, priority=priority,
                                       name=name, timeout=timeout,
                                       work_kind=work_kind,
                                       admission_timeout=1.0)
                return target.name, future
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
        with self._lock:
            self.stats["dispatch_errors"] += 1
        try:
            from .department import record_workspace_outcome
            record_workspace_outcome(
                "dispatch", False, status="errored",
                detail=f"{type(last_exc).__name__}: {last_exc}"[:200])
        except Exception:  # noqa: BLE001 - learning never breaks work
            pass
        raise last_exc  # type: ignore[misc]

    def _pick_excluding(self, affinity: str,
                        exclude: set[str]) -> VirtualCPU:
        with self._lock:
            alive = [v for v in self._vcpus.values()
                     if v.name not in exclude
                     and v.status in (VcpuStatus.IDLE, VcpuStatus.BUSY)]
            if not alive:
                alive = [v for v in self._vcpus.values()
                         if v.name not in exclude
                         and v.status != VcpuStatus.OFFLINE]
            if not alive:
                raise RuntimeError("workspace has no live VCPUs")
        def score(v: VirtualCPU) -> tuple:
            mismatch = 0.15 if v.kind != affinity and affinity in KINDS \
                else 0.0
            paused = 0.5 if v.status == VcpuStatus.PAUSED else 0.0
            wear = (v.stats["tasks_run"] % 1000) / 1000.0 * 0.01
            return (v.load + mismatch + paused + wear, v.index)
        return min(alive, key=score)

    def map(self, fn: Callable[..., Any], iterable: Iterable[Any], *,
            affinity: str = "balanced", priority: int = 0,
            timeout: float = 0.0,
            work_kind: str = "") -> list[Future]:
        """Submit ``fn(x)`` for every ``x``.  Returns Futures in order."""
        futures: list[Future] = []
        for x in iterable:
            _, fut = self.submit(fn, x, affinity=affinity, priority=priority,
                                 timeout=timeout, work_kind=work_kind,
                                 name=getattr(fn, "__name__", "map"))
            futures.append(fut)
        return futures

    def rebalance(self) -> int:
        """Work-stealing pass (Tokio-style): idle cores steal half the
        queued work of the busiest core.  Returns tasks moved.

        Cheaper than scaling — the autoscaler runs this before deciding
        to grow, so a lopsided queue doesn't buy a core it doesn't need.
        """
        with self._lock:
            vcpus = list(self._vcpus.values())
        idle = [v for v in vcpus
                if v.status == VcpuStatus.IDLE and v.queue_depth() == 0]
        donors = sorted(
            (v for v in vcpus
             if v.status in (VcpuStatus.IDLE, VcpuStatus.BUSY)
             and v.queue_depth() > 1),
            key=lambda v: v.queue_pressure, reverse=True)
        if not idle or not donors:
            return 0
        moved = 0
        for thief in idle:
            if not donors:
                break
            donor = donors[0]
            if donor is thief or donor.queue_depth() <= 1:
                continue
            moved += thief.steal_from(donor)
            donors.sort(key=lambda v: v.queue_pressure, reverse=True)
        if moved:
            self._emit("workspace.rebalanced", moved=moved)
        return moved

    # ── autoscaling ──────────────────────────────────────────────────────────
    def _fleet_busy(self) -> float:
        with self._lock:
            alive = [v for v in self._vcpus.values()
                     if v.status != VcpuStatus.OFFLINE]
        if not alive:
            return 0.0
        return sum(v.busy_fraction for v in alive) / len(alive)

    def _fleet_pressure(self) -> float:
        with self._lock:
            alive = [v for v in self._vcpus.values()
                     if v.status != VcpuStatus.OFFLINE]
        if not alive:
            return 0.0
        return sum(v.queue_pressure for v in alive) / len(alive)

    def _note_metrics(self, now: float, busy: float, pressure: float) -> None:
        self._metric_history.append((now, busy, pressure))

    def _predict_pressure(self, now: float) -> float:
        """Linear extrapolation of queue pressure one interval ahead.

        Catches a queue that's *climbing* before busy_fraction saturates —
        the autoscaler grows on the forecast, not just the present.
        """
        hist = list(self._metric_history)
        if len(hist) < 2:
            return 0.0
        (t0, _, p0), (t1, _, p1) = hist[0], hist[-1]
        dt = max(1e-3, t1 - t0)
        rate = (p1 - p0) / dt
        if rate <= 0:
            return p1
        return min(1.0, p1 + rate * self.autoscale_interval)

    def autoscale_tick(self) -> str:
        """One growth/shrink decision.  Returns the action taken
        ('' = no change).  Safe to call from the watch loop too.

        HPA-style: the desired size is *proportional* to load
        (``ceil(current × signal)``), a 10% deadband stops flapping,
        scale-up is fast and multi-core, scale-down is slow and single —
        and a work-stealing rebalance runs first so a lopsided queue
        doesn't buy cores it doesn't need.
        """
        if not self._autoscale:
            return ""
        now = time.time()
        if now - self._last_scale < self.autoscale_interval:
            return ""
        busy = self._fleet_busy()
        pressure = self._fleet_pressure()
        self._note_metrics(now, busy, pressure)
        # steal before scaling: free capacity hiding on idle cores
        if pressure > 0.2:
            self.rebalance()
            pressure = self._fleet_pressure()
        # Profile-aware thresholds: an aggressive (low-RAM) posture earns a
        # new core only at higher load, and gives cores back earlier.
        up_busy, down_busy = _SCALE_UP_BUSY, _SCALE_DOWN_BUSY
        if self.memory_pressure == "aggressive":
            up_busy = min(0.95, up_busy + 0.15)
            down_busy = min(0.30, down_busy + 0.15)
        elif self.memory_pressure == "relaxed":
            up_busy = max(0.5, up_busy - 0.05)
        with self._lock:
            current = len(self._vcpus)

        # combined hot signal: busy ratio, queue-pressure ratio, forecast
        forecast = self._predict_pressure(now)
        hot = max(busy / up_busy, pressure / _SCALE_UP_PRESSURE,
                  forecast / _SCALE_UP_PRESSURE)
        if hot > 1.0 + _SCALE_TOLERANCE:
            if self._hot_since is None:
                self._hot_since = now
            if now - self._hot_since >= self.autoscale_interval \
                    and current < self.max_vcpus:
                desired = min(self.max_vcpus,
                              max(current + 1, math.ceil(current * hot)))
                # 0 = unlimited: min(0, ...) would scale by zero cores.
                _up = scale_up_step()
                step = desired - current if _up == 0 else min(_up, desired - current)
                why = (f"autoscale: hot (busy {busy:.0%}, pressure "
                       f"{pressure:.0%}, forecast {forecast:.0%})")
                self.scale_up(step, reason=why)
                self._hot_since = None
                return f"scaled up +{step} → {len(self._vcpus)} ({why})"
        else:
            self._hot_since = None

        if busy < down_busy and pressure < _SCALE_DOWN_PRESSURE:
            if self._idle_since is None:
                self._idle_since = now
            if now - self._idle_since >= _SCALE_DOWN_IDLE_S \
                    and current > self.min_vcpus:
                idle_for = now - (self._idle_since or now)
                why = (f"autoscale: idle {idle_for:.0f}s "
                       f"(busy {busy:.0%})")
                # 0 = unlimited: scale_down(0) would remove zero cores.
                _down = scale_down_step()
                _shrink = (current - self.min_vcpus if _down == 0
                           else _down)
                self.scale_down(_shrink, reason=why)
                self._idle_since = None
                return f"scaled down → {len(self._vcpus)} ({why})"
        else:
            self._idle_since = None
        return ""


    # ── reporting ────────────────────────────────────────────────────────────
    def status(self) -> dict[str, Any]:
        """The whole farm in one dict — for the AI, the CLI, the bus."""
        vcpu_rows = [v.to_dict() for v in self.vcpus()]
        alive = [v for v in vcpu_rows
                 if v["status"] != VcpuStatus.OFFLINE]
        busy = sum(v["busy_fraction"] for v in alive) / len(alive) \
            if alive else 0.0
        queued = sum(v["queue"] for v in vcpu_rows)
        return {
            "profile": self.profile.to_dict(),
            "vcpus": len(vcpu_rows),
            "kinds": self.kind_counts(),
            "min_vcpus": self.min_vcpus,
            "target_vcpus": self.target_vcpus,
            "max_vcpus": self.max_vcpus,
            "fleet_lane_occupancy": round(busy, 3),
            "fleet_busy": round(busy, 3),  # deprecated: lane occupancy, not host CPU
            "fleet_pressure": round(self._fleet_pressure(), 3),
            "queued_total": queued,
            "autoscale": self._autoscale,
            "last_scale": self.last_scale_reason,
            "scale_history": self.scale_history(5),
            "stats": {
                "scaled_up": self.stats["scaled_up"],
                "scaled_down": self.stats["scaled_down"],
                "dispatched": self.stats["dispatched"],
                "dispatch_errors": self.stats["dispatch_errors"],
            },
            "details": vcpu_rows,
            "remote": (self._remote_farm.to_dict()
                       if self._remote_farm is not None else None),
            "boxes": (self._box_farm.status()
                      if self._box_farm is not None else None),
        }

    def summary_line(self) -> str:
        st = self.status()
        states: dict[str, int] = {}
        for v in st["details"]:
            states[v["status"]] = states.get(v["status"], 0) + 1
        label = " ".join(f"{n}{k[0].upper()}{k[1:]}"
                         for k, n in sorted(states.items()))
        kinds = " ".join(f"{k}:{n}" for k, n in sorted(st["kinds"].items()))
        return (f"workspace: {st['vcpus']} vcpu(s) [{label}] "
                f"lane-occupancy {st['fleet_lane_occupancy']:.0%} (synthetic, not host CPU) pressure {st['fleet_pressure']:.0%} "
                f"queued {st['queued_total']} kinds({kinds}) "
                f"profile={st['profile']['kind']} "
                f"envelope {st['min_vcpus']}-{st['target_vcpus']}-{st['max_vcpus']}")

    @staticmethod
    def _bar(frac: float, width: int = 10) -> str:
        filled = int(round(min(1.0, max(0.0, frac)) * width))
        return "█" * filled + "░" * (width - filled)

    def render_status(self) -> str:
        """God-tier farm view: one ASCII table for the CLI/chat.

        Pure (returns a string, never prints) so the AI, the CLI, and
        tests all share it.
        """
        st = self.status()
        rows = st["details"]
        lines = [
            f"⚙ workspace farm · profile={st['profile']['kind']} · "
            f"{st['vcpus']} vcpu(s) · lane-occupancy {st['fleet_lane_occupancy']:.0%} (synthetic) · "
            f"pressure {st['fleet_pressure']:.0%} · queued {st['queued_total']}",
            f"  envelope {st['min_vcpus']}-{st['target_vcpus']}-{st['max_vcpus']}"
            f" · autoscale {'on' if st['autoscale'] else 'off'}"
            + (f" · last: {st['last_scale']}" if st["last_scale"] else ""),
            "┌──────────┬──────────┬────────┬──────────────┬──────┬───────┬───────┐",
            "│ vcpu     │ kind     │ status │ load         │ lane │ queue │ tasks │",
            "├──────────┼──────────┼────────┼──────────────┼──────┼───────┼───────┤",
        ]
        glyph = {"idle": "○", "busy": "●", "paused": "⏸",
                 "offline": "✕", "error": "⚠"}
        for v in sorted(rows, key=lambda r: r["index"]):
            s = v["stats"]
            tasks = s["tasks_run"] + s["tasks_failed"]
            lines.append(
                f"│ {v['id'][:8]:<8} │ {v['kind'][:8]:<8} │ "
                f"{glyph.get(v['status'], '?')} {v['status'][:6]:<6} │ "
                f"{self._bar(v['load'])} │ {v['busy_fraction']:>4.0%} │ "
                f"{v['queue']:>3}/{v['max_queue']:<3} │ {tasks:>5} │")
        lines.append(
            "└──────────┴──────────┴────────┴──────────────┴──────┴───────┴───────┘")
        hist = self.scale_history(3)
        if hist:
            lines.append("  scale history:")
            for h in hist:
                arrow = "▲" if h["direction"] == "up" else "▼"
                lines.append(f"    {arrow} {h['direction']} {h['n']:+d} → "
                             f"{h['vcpus']} vcpus — {h['reason'][:70]}")
        return "\n".join(lines)

    # ── lifecycle ────────────────────────────────────────────────────────────
    def shutdown(self, *, drain: bool = False) -> None:
        self._stop = True
        self._wake.set()
        thread, self._thread = self._thread, None
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=3.0)
        cores = self.vcpus()
        with self._lock:
            self._vcpus.clear()
        # Parallel stop: serial 2s joins made shutdown O(cores) slow
        # and blocked callers behind every stuck core in turn.
        threads = [threading.Thread(
            target=v.stop, kwargs={"drain": drain, "timeout": 2.0},
            daemon=True, name=f"nm-stop-{v.name}") for v in cores]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=3.0)

    def __del__(self):
        # Last-resort cleanup: any workspace an owner forgot to shut down
        # (e.g. one spawned ad hoc by a tool or chat handler) must not keep
        # its VCPU threads alive forever — a leaked fleet of threads
        # exhausts fork headroom and breaks sandboxed code execution.
        try:
            self.shutdown()
        except Exception:  # noqa: BLE001 - GC must never raise
            pass

    def _emit(self, event: str, **data: Any) -> None:
        bus = getattr(self.context, "bus", None) if self.context else None
        if bus is None:
            return
        try:
            bus.emit(event, **data)
        except Exception:  # noqa: BLE001 - telemetry is a bonus
            pass


def _autoscale_worker(ws_ref: "weakref.ref") -> None:
    """Thread target for the autoscale ticker.

    Holds only a WEAK reference to its workspace during the long wait —
    just the Event and the interval, neither of which references the
    workspace. A strong reference (bound-method target or a frame local
    held across the wait) would keep a dead workspace alive forever, so
    its __del__ never ran and its VCPU thread pool never stopped: every
    leaked fleet would permanently eat fork headroom.
    """
    while True:
        ws = ws_ref()
        if ws is None:
            return
        event, interval = ws._wake, ws.autoscale_interval
        ws = None  # release before the long wait
        if event.wait(timeout=interval):
            event.clear()
        ws = ws_ref()
        if ws is None or ws._stop:
            return
        try:
            action = ws.autoscale_tick()
            if action:
                ws._emit("workspace.scaled", action=action,
                         count=len(ws.vcpus()))
        except Exception:  # noqa: BLE001 - autoscale must never die
            pass
        ws = None  # release before the next wait


def build_workspace(context: Any = None) -> "Workspace":
    """Build a Workspace from the context's settings (or defaults)."""
    settings = getattr(context, "settings", None) if context else None
    ws = getattr(settings, "workspace", None) if settings else None
    tune = (getattr(context, "extras", None) or {}).get("tune") if context else None
    return Workspace(
        context,
        profile=str(getattr(ws, "profile", "") or ""),
        vcpus=int(getattr(ws, "vcpus", 0) or 0),
        min_vcpus=int(getattr(ws, "min_vcpus", 0) or 0),
        max_vcpus=int(getattr(ws, "max_vcpus", 0) or 0),
        autoscale=bool(getattr(ws, "autoscale", True)),
        autoscale_interval=float(getattr(ws, "autoscale_interval", 30.0)
                                 or 30.0),
        memory_pressure=str(getattr(tune, "memory_pressure", "") or ""),
    )
