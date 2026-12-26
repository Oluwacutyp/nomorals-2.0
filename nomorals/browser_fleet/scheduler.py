"""Fleet scheduler: per-account lanes, parallel across accounts.

Ordering contract: jobs for one account run strictly in submission order
(one browser, one session, no interleaving); jobs for different accounts
run in parallel up to the profile's concurrency. The owner's interactive
lane is never queued behind background work: owner jobs preempt queued
background jobs for the next free slot. Instant stop: ``stop_all`` /
``stop_account`` cancel queued work immediately and signal running work
to halt between steps — owner sovereignty over the fleet is absolute.

Profile-aware sizing: capability is identical on every profile; only
numbers adapt (concurrency, budgets). A tiny host runs the same fleet
with fewer parallel browsers, never a lesser fleet.
"""
from __future__ import annotations

import itertools
import threading
import time
from concurrent.futures import Future
from dataclasses import dataclass, field

from ..core.farm_executor import FarmThreadPoolExecutor

PROFILES = {
    # name: (max_parallel_browsers, default step budget, default job seconds)
    "tiny": (1, 40, 180),
    "small": (2, 60, 300),
    "standard": (4, 100, 600),
    "workstation": (8, 200, 900),
    "server": (16, 400, 1800),
}


@dataclass(frozen=True)
class FleetSizing:
    profile: str
    max_parallel: int
    step_budget: int
    job_timeout_s: float

    @classmethod
    def for_profile(cls, profile: str = "standard", *,
                    cpu_count: int | None = None,
                    memory_gb: float | None = None) -> "FleetSizing":
        if profile == "auto":
            cpu = cpu_count or 2
            mem = memory_gb or 4
            if cpu <= 1 or mem <= 2:
                profile = "tiny"
            elif cpu <= 2 or mem <= 4:
                profile = "small"
            elif cpu <= 4 or mem <= 8:
                profile = "standard"
            elif cpu <= 8 or mem <= 16:
                profile = "workstation"
            else:
                profile = "server"
        if profile not in PROFILES:
            raise ValueError(f"unknown profile {profile!r}; "
                             f"choose from {sorted(PROFILES)} or 'auto'")
        parallel, steps, timeout = PROFILES[profile]
        return cls(profile=profile, max_parallel=parallel,
                   step_budget=steps, job_timeout_s=float(timeout))


@dataclass
class Job:
    account_id: str
    run: object                      # callable(stop_event) -> PlanResult-like
    lane: str = "background"         # "owner" | "background"
    label: str = ""
    seq: int = 0
    future: Future = field(default_factory=Future)
    stop_event: threading.Event = field(default_factory=threading.Event)


class FleetScheduler:
    def __init__(self, sizing: FleetSizing | None = None):
        self.sizing = sizing or FleetSizing.for_profile("standard")
        # Browser jobs wait on pages/network: io work, declared so
        # the farm routes it off the interactive lanes.
        self._executor = FarmThreadPoolExecutor(
            max_workers=self.sizing.max_parallel,
            thread_name_prefix="browser-fleet",
            department="browser_fleet", work_kind="io")
        self._lock = threading.Lock()
        self._seq = itertools.count()
        self._queues: dict = {}       # account_id -> [Job] FIFO lane
        self._running: dict = {}      # account_id -> Job
        self._slots_used = 0
        self._stopped = False
        self._account_stops: set = set()

    # ------------------------------------------------------------ submit
    def submit(self, account_id: str, run, *, lane: str = "background",
               label: str = "") -> Future:
        if lane not in ("owner", "background"):
            raise ValueError(f"unknown lane {lane!r}")
        job = Job(account_id=account_id, run=run, lane=lane, label=label)
        with self._lock:
            if self._stopped or account_id in self._account_stops:
                job.future.set_result(_stopped_result())
                return job.future
            job.seq = next(self._seq)
            self._queues.setdefault(account_id, []).append(job)
        self._dispatch()
        return job.future

    def _dispatch(self):
        with self._lock:
            while self._slots_used < self.sizing.max_parallel and not self._stopped:
                # Candidate = head of each idle account's lane. Owner lane
                # first, then submission order.
                candidates = [q[0] for acct, q in self._queues.items()
                              if q and acct not in self._running]
                if not candidates:
                    return
                candidates.sort(key=lambda j: (0 if j.lane == "owner" else 1, j.seq))
                job = candidates[0]
                self._queues[job.account_id].pop(0)
                self._running[job.account_id] = job
                self._slots_used += 1
                self._executor.submit(self._execute, job)

    def _execute(self, job: Job):
        started = time.monotonic()
        try:
            result = job.run(job.stop_event)
            if not job.future.done():
                job.future.set_result(result)
        except BaseException as exc:            # surfaced, never swallowed
            if not job.future.done():
                job.future.set_exception(exc)
        finally:
            with self._lock:
                self._running.pop(job.account_id, None)
                self._slots_used -= 1
            self._dispatch()

    # ------------------------------------------------------ owner control
    def stop_account(self, account_id: str) -> int:
        """Instant stop for one account: queued jobs cancelled, running
        job signalled. Returns how many jobs were affected."""
        affected = 0
        with self._lock:
            self._account_stops.add(account_id)
            for job in self._queues.pop(account_id, []):
                job.stop_event.set()
                if not job.future.done():
                    job.future.set_result(_stopped_result())
                affected += 1
            running = self._running.get(account_id)
            if running is not None:
                running.stop_event.set()
                affected += 1
        return affected

    def resume_account(self, account_id: str) -> None:
        with self._lock:
            self._account_stops.discard(account_id)

    def stop_all(self) -> int:
        """Owner kill-switch for the whole fleet."""
        affected = 0
        with self._lock:
            self._stopped = True
            for queue in self._queues.values():
                for job in queue:
                    job.stop_event.set()
                    if not job.future.done():
                        job.future.set_result(_stopped_result())
                    affected += 1
            self._queues.clear()
            for job in self._running.values():
                job.stop_event.set()
                affected += 1
        return affected

    def resume(self) -> None:
        with self._lock:
            self._stopped = False
            self._account_stops.clear()

    @property
    def stopped(self) -> bool:
        return self._stopped

    def status(self) -> dict:
        with self._lock:
            return {
                "profile": self.sizing.profile,
                "max_parallel": self.sizing.max_parallel,
                "running": {a: j.label or j.lane
                            for a, j in self._running.items()},
                "queued": {a: len(q) for a, q in self._queues.items() if q},
                "stopped": self._stopped,
                "stopped_accounts": sorted(self._account_stops),
            }

    def shutdown(self, wait: bool = True):
        self.stop_all()
        self._executor.shutdown(wait=wait)


def _stopped_result():
    from .planner import PlanResult
    return PlanResult(ok=False, label="stopped")
