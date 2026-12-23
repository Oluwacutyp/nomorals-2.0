"""Idle scheduling entrypoints for the tech radar (wave 19).

The radar already knew *what* idle work exists (``idle_jobs``); this
module gives the integrator *when and how* to run it: labelled,
cooperative, preemptible schedule specs the farm/scheduler can drive
without the radar starting threads, timers or sockets.  Sources,
prototypes and appliers stay injected seams -- an idle scan only
calls fetchers the integrator registered.

Integrator sketch::

    from nomorals.tech_radar import TechRadarDepartment
    dept = TechRadarDepartment()
    dept.add_fetcher("mtproto-layers", fetch_layers)  # injected
    for spec in dept.idle_schedule():
        scheduler.add_job(spec.name, spec.interval_s,
                          lambda s=spec: s.submit(farm))
    # or one cycle now, on idle slices only:
    dept.submit_idle_cycle(farm)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Iterator, Optional

from ..core.lanes import IDLE_CATEGORIES
from .radar import IdleJob, TechRadar

__all__ = ["IdleScheduleSpec", "JOB_INTERVALS_S",
           "tech_radar_idle_schedule", "run_idle_cycle",
           "submit_idle_cycle", "register_idle_schedule"]

#: Default cadence per idle job kind (seconds).  Radar work is
#: daily-cadence research; assumption audits are the slowest because
#: stale assumptions decay over weeks, not minutes.
JOB_INTERVALS_S = {"scan": 3600, "evaluate": 1800, "prototype": 7200,
                   "assumption_audit": 86400, "benchmark": 3600}


@dataclass(frozen=True)
class IdleScheduleSpec:
    """One schedulable idle job.  ``make_work`` is a factory so each
    scheduled run gets a fresh cooperative generator."""
    name: str
    category: str
    label: str
    interval_s: float
    description: str
    make_work: Callable[[], Iterator[dict[str, Any]]]
    preemptible: bool = True
    cooperative: bool = True

    def __post_init__(self) -> None:
        if self.category not in IDLE_CATEGORIES:
            raise ValueError(
                f"idle category {self.category!r} not in "
                f"{IDLE_CATEGORIES}; idle work must be labelled "
                "useful work")
        if self.interval_s <= 0:
            raise ValueError("interval_s must be positive")

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "category": self.category,
                "label": self.label, "interval_s": self.interval_s,
                "description": self.description,
                "preemptible": self.preemptible,
                "cooperative": self.cooperative}

    def submit(self, farm: Any) -> Any:
        """Submit one run to anything honouring the farm idle API
        (``submit_idle(work, category=, label=)``)."""
        return farm.submit_idle(self.make_work, category=self.category,
                                label=self.label)


def _spec_for(radar: TechRadar, job: IdleJob) -> IdleScheduleSpec:
    return IdleScheduleSpec(
        name=f"tech_radar_{job.kind}",
        category=job.category,
        label=job.label,
        interval_s=JOB_INTERVALS_S.get(job.kind, 3600),
        description=f"tech radar idle {job.kind}: {job.label}",
        make_work=lambda job=job: radar.run_idle_job(job))


def tech_radar_idle_schedule(radar: Optional[TechRadar] = None, *,
                             include_producers: bool = False,
                             ) -> list[IdleScheduleSpec]:
    """Schedule specs for every idle job the radar currently has
    (source scans, re-evaluations, prototypes, assumption audit,
    be-first benchmarks).  Re-call after scans/ingests: new signals
    add new labelled jobs.

    ``include_producers=True`` (wave 22, the boot wiring) adds the
    code-side producer cycle -- stale-assumption audit, dependency
    drift, platform matrix gaps, department benchmark gaps -- as
    labelled daily learning work against the durable radar.  Default
    off so bare schedule construction stays hermetic (no repo scan,
    no state writes) for tests and dry runs."""
    radar = radar or TechRadar()
    specs = [_spec_for(radar, job) for job in radar.idle_jobs()]
    if include_producers:
        from .producers import producer_idle_schedule
        specs = producer_idle_schedule() + specs
    return specs


def run_idle_cycle(radar: Optional[TechRadar] = None, *,
                   schedule: Optional[list[IdleScheduleSpec]] = None,
                   ) -> Iterator[dict[str, Any]]:
    """One full idle cycle as a single cooperative generator: yields
    every job's slices in turn, preemptible between any two slices."""
    for spec in schedule or tech_radar_idle_schedule(radar):
        yield {"label": spec.label, "category": spec.category,
               "stage": "job_start", "job": spec.name}
        yield from spec.make_work()
        yield {"label": spec.label, "category": spec.category,
               "stage": "job_done", "job": spec.name}


def submit_idle_cycle(farm: Any, radar: Optional[TechRadar] = None, *,
                      schedule: Optional[list[IdleScheduleSpec]] = None,
                      ) -> list[dict[str, Any]]:
    """Submit one run of every idle job to the farm's idle lane.
    Returns [{name, category, label, future}] for the integrator."""
    return [{"name": spec.name, "category": spec.category,
             "label": spec.label, "future": spec.submit(farm)}
            for spec in schedule or tech_radar_idle_schedule(radar)]


def register_idle_schedule(scheduler: Any, farm: Any,
                           radar: Optional[TechRadar] = None, *,
                           schedule: Optional[list[IdleScheduleSpec]] = None,
                           ) -> list[str]:
    """Register each spec's interval with a duck-typed scheduler:
    ``add_job(name, interval_s, callback)``, ``schedule(interval_s,
    callback, name=...)`` or ``every(interval_s, callback)``.  The
    callback only submits labelled idle work to the farm -- it never
    runs the work on the scheduler/owner lane."""
    specs = schedule or tech_radar_idle_schedule(radar)
    registered = []
    for spec in specs:
        callback = (lambda s=spec: s.submit(farm))
        if hasattr(scheduler, "add_job"):
            scheduler.add_job(spec.name, spec.interval_s, callback)
        elif hasattr(scheduler, "schedule"):
            scheduler.schedule(spec.interval_s, callback, name=spec.name)
        elif hasattr(scheduler, "every"):
            scheduler.every(spec.interval_s, callback)
        else:
            raise TypeError(
                "scheduler must offer add_job(name, interval_s, cb), "
                "schedule(interval_s, cb, name=) or every(interval_s, "
                "cb); or drive tech_radar_idle_schedule() specs "
                "directly")
        registered.append(spec.name)
    return registered
