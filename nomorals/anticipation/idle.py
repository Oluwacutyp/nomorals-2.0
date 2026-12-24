"""Idle scheduling entrypoints for anticipatory cognition (wave 19).

The integrator schedules these on the vCPU farm / scheduler; nothing
here starts a thread, timer or socket.  Every job is:

* **labelled** with a core idle category (speculative / evals /
  learning / cache_warming) -- unlabelled idle work is refused;
* **cooperative + preemptible**: ``make_work()`` returns a generator
  that yields progress slices; the farm yields the slice to owner
  work instantly, and abandoning/closing the generator mid-cycle is
  a clean preemption (no state is left half-written: priors and
  curriculum teaching are idempotent, simulation is read-only);
* **useful**: deep simulation of the actions Devon is likeliest to
  take next, held-out foresight scoring, curriculum refresh, and
  pre-mortem cache warming for common actions.

Integrator sketch::

    from nomorals.anticipation import AnticipationDepartment
    dept = AnticipationDepartment()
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
from .curriculum import evaluate_foresight, teach_curriculum
from .engine import AnticipationEngine
from .world import ActionSpec

__all__ = ["IdleScheduleSpec", "DEFAULT_REHEARSAL_ACTIONS",
           "anticipation_idle_schedule", "run_idle_cycle",
           "submit_idle_cycle", "register_idle_schedule"]

#: The futures worth rehearsing in idle slices: the public-first,
#: multi-surface actions where surprise is expensive.
DEFAULT_REHEARSAL_ACTIONS: tuple[ActionSpec, ...] = (
    ActionSpec("deploy the new build to the running service",
               dependencies=("gateway",), assumes=("gateway",),
               long_running=True),
    ActionSpec("broadcast an announcement to every community group",
               surfaces=("tg_group", "wa_group"),
               tenants=("g1", "g2", "g3")),
    ActionSpec("onboard a stranger into a tenant group",
               surfaces=("tg_group", "wa_group"),
               actors=("stranger", "group_admin")),
    ActionSpec("apply a tenant config update across communities",
               tenants=("t1", "t2"), surfaces=("config_store",)),
    ActionSpec("poll an external dependency for account state",
               dependencies=("external_api",), long_running=True),
)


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


def _simulate_work(engine: AnticipationEngine, budget: int,
                   ) -> Iterator[dict[str, Any]]:
    for action in DEFAULT_REHEARSAL_ACTIONS:
        yield from engine.simulate_idle(action, budget=budget,
                                        category="speculative")
        yield {"category": "speculative",
               "label": "anticipation:idle:simulate",
               "stage": "action_done", "action": action.description}


def _foresight_work(budget: int) -> Iterator[dict[str, Any]]:
    yield {"category": "evals", "label": "anticipation:idle:foresight",
           "stage": "start"}
    result = evaluate_foresight(budget=budget)
    yield {"category": "evals", "label": "anticipation:idle:foresight",
           "stage": "scored", "before": result["before"],
           "after": result["after"],
           "top10_delta": result["top10_delta"]}


def _curriculum_work(engine: AnticipationEngine
                     ) -> Iterator[dict[str, Any]]:
    yield {"category": "learning",
           "label": "anticipation:idle:curriculum", "stage": "start"}
    taught = teach_curriculum(engine)
    yield {"category": "learning",
           "label": "anticipation:idle:curriculum", "stage": "taught",
           "taught": taught["taught"]}


def _cache_warm_work(engine: AnticipationEngine, budget: int,
                     ) -> Iterator[dict[str, Any]]:
    for action in DEFAULT_REHEARSAL_ACTIONS:
        pm = engine.pre_mortem(action, budget=budget)
        yield {"category": "cache_warming",
               "label": "anticipation:idle:premortem_cache",
               "stage": "warmed", "action": action.description,
               "verdict": pm.verdict,
               "top_risk": (pm.mitigations[0].mechanism
                            if pm.mitigations else None)}


def anticipation_idle_schedule(
        engine: Optional[AnticipationEngine] = None, *,
        simulate_budget: int = 2000, foresight_budget: int = 40,
        cache_budget: int = 240,
        drill_wiring: Any = None,
        include_drills: bool = True) -> list[IdleScheduleSpec]:
    """The labelled idle schedule for anticipation.  Intervals are
    defaults for the integrator's scheduler, not timers started here.

    Wave 61: the schedule includes the live drill tick — the
    production caller that refreshes guard proofs against the real
    guards (fake legs, profile-sized slices, proof persisted per
    mechanism).  The partner runtime already drives this schedule
    on the farm idle lane, so drills run off the hot path and the
    owner lane never waits behind them."""
    engine = engine or AnticipationEngine()
    specs = [
        IdleScheduleSpec(
            "anticipation_simulate", "speculative",
            "idle:speculative:anticipation:simulate", 900,
            "deep pre-mortem simulation of likely next actions",
            lambda: _simulate_work(engine, simulate_budget)),
        IdleScheduleSpec(
            "anticipation_foresight_eval", "evals",
            "idle:evals:anticipation:foresight", 3600,
            "held-out foresight scoring (before/after curriculum)",
            lambda: _foresight_work(foresight_budget)),
        IdleScheduleSpec(
            "anticipation_curriculum_refresh", "learning",
            "idle:learning:anticipation:curriculum", 86400,
            "re-teach incident classes into priors/world model",
            lambda: _curriculum_work(engine)),
        IdleScheduleSpec(
            "anticipation_premortem_cache", "cache_warming",
            "idle:cache_warming:anticipation:premortem", 1800,
            "warm pre-mortems for common actions",
            lambda: _cache_warm_work(engine, cache_budget)),
    ]
    if include_drills:
        def _drill_work() -> Iterator[dict[str, Any]]:
            wiring = drill_wiring
            if wiring is None:
                from .drill_wiring import LiveDrillWiring
                wiring = LiveDrillWiring(engine)
            yield from wiring.tick_slices()
        specs.append(IdleScheduleSpec(
            "anticipation_drill_guards", "evals",
            "idle:evals:anticipation:drill_guards", 3600,
            "live guard drills: refresh proof against real guards "
            "(fake legs, oldest/failed proof first)",
            _drill_work))
    return specs


def run_idle_cycle(engine: Optional[AnticipationEngine] = None, *,
                   schedule: Optional[list[IdleScheduleSpec]] = None,
                   ) -> Iterator[dict[str, Any]]:
    """One full idle cycle as a single cooperative generator: yields
    every job's slices in turn, so a scheduler/farm can preempt
    between any two slices and resume or abandon cleanly."""
    for spec in schedule or anticipation_idle_schedule(engine):
        yield {"label": spec.label, "category": spec.category,
               "stage": "job_start", "job": spec.name}
        yield from spec.make_work()
        yield {"label": spec.label, "category": spec.category,
               "stage": "job_done", "job": spec.name}


def submit_idle_cycle(farm: Any,
                      engine: Optional[AnticipationEngine] = None, *,
                      schedule: Optional[list[IdleScheduleSpec]] = None,
                      ) -> list[dict[str, Any]]:
    """Submit one run of every idle job to the farm's idle lane.
    Returns [{name, category, label, future}] for the integrator."""
    return [{"name": spec.name, "category": spec.category,
             "label": spec.label, "future": spec.submit(farm)}
            for spec in schedule or anticipation_idle_schedule(engine)]


def register_idle_schedule(scheduler: Any, farm: Any,
                           engine: Optional[AnticipationEngine] = None, *,
                           schedule: Optional[list[IdleScheduleSpec]] = None,
                           ) -> list[str]:
    """Register each spec's interval with a duck-typed scheduler:
    ``add_job(name, interval_s, callback)``, ``schedule(interval_s,
    callback, name=...)`` or ``every(interval_s, callback)``.  The
    callback only submits labelled idle work to the farm -- it never
    runs the work on the scheduler/owner lane."""
    specs = schedule or anticipation_idle_schedule(engine)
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
                "cb); or drive anticipation_idle_schedule() specs "
                "directly")
        registered.append(spec.name)
    return registered
