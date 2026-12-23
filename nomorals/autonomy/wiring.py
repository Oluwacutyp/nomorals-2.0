"""Composition root for the autonomy satellite cluster (AA-35).

The six 2026-10-16 autonomy additions — the unified scheduler, the
budget governor, the owner rhythm, the why store, the preemption log,
prep-usage tracking — plus the two stateless function satellites
(:mod:`interruption` worth assessment, :mod:`model_weakness` learning
targets) were built as separate modules and then never assembled:
the queue client accepted its collaborators duck-typed and nothing
in production ever constructed the real ones, so no firing was ever
gated by the real rhythm/budget or explained into a real why store.

This module is the one place the cluster is assembled:

* :func:`build_stack` constructs the REAL satellites, persists their
  state under ``<base>/autonomy/``, and passes them to
  :class:`~nomorals.autonomy.unified.AutonomyQueueClient` — replacing
  the duck-typed stand-ins its constructor used to wait for.
* Wave 15: the client is wired to the CANONICAL scheduler
  (:class:`nomorals.agents.scheduler.Scheduler`) so firing/claim
  truth is canonical and the local queue is only the budget/rhythm
  gate record. Resolution order: explicit ``canonical_scheduler=``,
  then ``context.extras["scheduler"]`` (the boot-built engine), then
  a claim-client ``Scheduler(context)`` over ``context.db`` (the
  same construction other departments use; it never starts a second
  tick loop — claims fence through the shared ``schedule_jobs``
  table). No context/db means standalone local-lease mode.
* The stateless satellites need no construction; they are re-exported
  here so the composition root names the whole cluster in one place
  (``focus`` injects ``interruption.assess_worth`` the same way).

Consumers: ``nm why`` (cmdline) reads the why store and runs due work
through the stack's scheduler.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .budget import BudgetGovernor
from .interruption import assess_worth
from .model_weakness import learning_targets, record_model_weakness
from .preemption import PreemptionLog
from .rhythm import OwnerRhythm
from .unified import AutonomyQueueClient
from .usage import UsageTracker
from .why import WhyStore

__all__ = [
    "AutonomyStack",
    "build_stack",
    "build_unified_scheduler",
    "resolve_canonical_scheduler",
    "assess_worth",
    "learning_targets",
    "record_model_weakness",
]


@dataclass
class AutonomyStack:
    """The assembled cluster: one queue client + its real satellites.

    ``scheduler`` keeps its historical attribute name (callers read
    ``stack.scheduler``) but is an
    :class:`~nomorals.autonomy.unified.AutonomyQueueClient`;
    ``canonical_scheduler`` is the canonical engine it claims
    through, or None in standalone mode."""

    base_dir: Path
    scheduler: AutonomyQueueClient
    why_store: WhyStore
    preemption_log: PreemptionLog
    rhythm: OwnerRhythm
    budget: BudgetGovernor
    usage: UsageTracker
    canonical_scheduler: Any = None

    def schedule_mission(self, mission: Any, *, kind: str = "") -> str:
        """Schedule a mission on the unified scheduler AND record the
        prep with the usage tracker, so "did the prepared work get
        used" is measurable from the same composition root."""
        mission_id = self.scheduler.schedule_mission(mission)
        record = self.scheduler.get_mission(mission_id) or {}
        self.usage.record_prep(
            {"title": record.get("name") or record.get("goal") or mission_id,
             "kind": kind or "mission",
             "detail": str(record.get("goal") or "")})
        return mission_id


def stack_paths(base_dir: str | Path) -> dict[str, Path]:
    """Where the cluster's durable state lives under ``base_dir``."""
    root = Path(base_dir).expanduser() / "autonomy"
    return {
        "root": root,
        "queue": root / "unified_queue.json",
        "why": root / "why.jsonl",
        "preemptions": root / "preemptions.jsonl",
        "usage": root / "usage.json",
    }


def resolve_canonical_scheduler(context: Any = None,
                                explicit: Any = None) -> Any:
    """Resolve the canonical scheduler for the queue client.

    Explicit injection wins; then the boot engine the runtime
    publishes at ``context.extras["scheduler"]``; then, when the
    context carries a usable DB, a claim-client
    ``nomorals.agents.scheduler.Scheduler(context)`` over the same
    ``schedule_jobs`` table (never started — no second tick loop;
    its atomic claim is the cross-process fencing authority).
    Returns None for standalone local-lease mode. Never raises:
    a context that cannot yield a canonical engine leaves the
    client standalone rather than breaking stack construction."""
    if explicit is not None:
        return explicit
    extras = getattr(context, "extras", None)
    if isinstance(extras, dict) and extras.get("scheduler") is not None:
        return extras["scheduler"]
    db = getattr(context, "db", None)
    if db is None or not all(
            callable(getattr(db, name, None))
            for name in ("execute", "query", "transaction")):
        return None
    try:
        from ..agents.scheduler import Scheduler
        return Scheduler(context)
    except Exception:  # noqa: BLE001 - standalone fallback, see docstring
        return None


def build_stack(base_dir: str | Path, *,
                clock: Callable[[], float] | None = None,
                context: Any = None,
                settings: Any = None,
                canonical_scheduler: Any = None) -> AutonomyStack:
    """Assemble the cluster under ``base_dir`` (the nomorals home).

    The satellites share the scheduler's clock so a test (or a
    replayed boot) sees one consistent "now" across rhythm gates,
    budget days, and why records.
    """
    paths = stack_paths(base_dir)
    paths["root"].mkdir(parents=True, exist_ok=True)
    tick = clock or time.time
    why_store = WhyStore(paths["why"], clock=tick)
    preemption_log = PreemptionLog(paths["preemptions"], clock=tick)
    cfg = settings if settings is not None else context
    from .knobs import knob_int, knob_str
    rhythm = OwnerRhythm(
        quiet_start=knob_int(cfg, "rhythm_quiet_start", 22) % 24,
        quiet_end=knob_int(cfg, "rhythm_quiet_end", 7) % 24,
        intensity=(knob_str(cfg, "rhythm_intensity", "normal")
                   if knob_str(cfg, "rhythm_intensity", "normal")
                   in ("low", "normal", "high") else "normal"),
        clock=tick)
    # Budget governor with real ceilings from settings and, when a
    # context/db is available, delegation to cognition.ModelBudget.
    budget = BudgetGovernor(clock=tick, context=context,
                            settings=settings)
    usage = UsageTracker(paths["usage"], clock=tick)
    canonical = resolve_canonical_scheduler(context, canonical_scheduler)
    scheduler = AutonomyQueueClient(
        paths["queue"],
        why_store=why_store,
        rhythm=rhythm,
        budget=budget,
        preemption=preemption_log,
        clock=tick,
        canonical_scheduler=canonical,
    )
    return AutonomyStack(
        base_dir=Path(base_dir).expanduser(),
        scheduler=scheduler,
        why_store=why_store,
        preemption_log=preemption_log,
        rhythm=rhythm,
        budget=budget,
        usage=usage,
        canonical_scheduler=canonical,
    )


def build_unified_scheduler(base_dir: str | Path, *,
                            clock: Callable[[], float] | None = None,
                            context: Any = None,
                            settings: Any = None,
                            canonical_scheduler: Any = None,
                            ) -> AutonomyQueueClient:
    """Just the queue client, with the real satellites attached.
    (Historical function name; it builds an AutonomyQueueClient.)"""
    return build_stack(base_dir, clock=clock, context=context,
                       settings=settings,
                       canonical_scheduler=canonical_scheduler).scheduler
