"""Tech radar + be-first department (wave 17, builder O).

Devon watches technology move daily — new APIs, models, tools, platform
capabilities, Telegram MTProto layers, providers, libraries — scores
each signal against every department, prototypes what clears the bar
in a sandbox seam, gates adoption on before/after evals, and proposes
self-provisioning upgrades the owner can override or veto.  A
stale-assumption registry flags designs built on old limits, and the
be-first pipeline benchmarks the best existing thing, names the gap,
invents a route when no precedent exists, proves it on held-out cases
and surpasses the metric.  Idle farm slices do the labelled
research/eval work.

Layering: imports ``nomorals.core`` only (idle categories); sources,
prototype callables, sandbox runners and appliers are all injected
seams, so no live network or install happens inside the organ.
"""
from __future__ import annotations

from typing import Any

from .assumptions import AssumptionRegistry, seed_assumptions
from .ledger import Ledger
from .models import (Assumption, BeFirstMission, Benchmark,
                     DepartmentProfile, Evaluation, GateResult, Maturity,
                     Proposal, Prototype, Signal, SignalKind, Verdict)
from .radar import (GateSpec, IdleJob, Source, TechRadar,
                    default_departments)
from .idle import (IdleScheduleSpec, register_idle_schedule,
                   run_idle_cycle, submit_idle_cycle,
                   tech_radar_idle_schedule)
from .sandbox import Sandbox

__all__ = [
    "Assumption", "AssumptionRegistry", "BeFirstMission", "Benchmark",
    "DepartmentProfile", "Evaluation", "GateResult", "GateSpec",
    "IdleJob", "Ledger", "Maturity", "Proposal", "Prototype", "Sandbox",
    "Signal", "SignalKind", "Source", "TechRadar", "TechRadarDepartment",
    "IdleScheduleSpec", "Verdict", "default_departments",
    "register_idle_schedule", "run_idle_cycle", "seed_assumptions",
    "submit_idle_cycle", "tech_radar_idle_schedule",
]


class TechRadarDepartment:
    """Standalone department facade: operable on its own (scan,
    evaluate, prototype, propose, audit, be-first, idle) and composable
    into the whole via the radar it exposes."""

    name = "tech_radar"

    def __init__(self, radar: TechRadar | None = None, **kw: Any) -> None:
        self.radar = radar or TechRadar(**kw)

    def scan(self, **kw: Any) -> dict[str, Any]:
        return self.radar.scan(**kw)

    def add_fetcher(self, name: str, fetch: Any, **kw: Any) -> Source:
        return self.radar.add_fetcher(name, fetch, **kw)

    def audit_assumptions(self, **kw: Any) -> list[Assumption]:
        return self.radar.audit_assumptions(**kw)

    def idle_jobs(self) -> list[IdleJob]:
        return self.radar.idle_jobs()

    def submit_idle(self, farm: Any) -> list[Any]:
        return self.radar.submit_idle(farm)

    # -- idle scheduling (wave 19): labelled, preemptible farm work --
    def idle_schedule(self) -> list[IdleScheduleSpec]:
        return tech_radar_idle_schedule(self.radar)

    def submit_idle_cycle(self, farm: Any) -> list[dict[str, Any]]:
        return submit_idle_cycle(farm, self.radar)

    def register_idle(self, scheduler: Any, farm: Any) -> list[str]:
        return register_idle_schedule(scheduler, farm, self.radar)

    def health(self) -> dict[str, Any]:
        return self.radar.health()
