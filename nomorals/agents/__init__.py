"""L5 multi-agent orchestration."""

from __future__ import annotations

from ..core.tasks import Task, TaskGraph, TaskKind, TaskState
from .base import Agent, AgentResult, Budget
from .blackboard import Blackboard
from .context import AgentContext
from .db_agent import (
    DbAgent,
    get_db_agent,
    set_db_agent,
    start_db_agent,
    stop_db_agent,
)
from .orchestrator import (
    MasterOrchestrator,
    OrchestratorPlan,
    OrchestratorPlanStep,
    Plan,
    PlanStep,
    Reevaluation,
)
from .runtime import ExecutionReport, HybridExecutor
from .supervisor import Supervisor

__all__ = [
    "Agent",
    "AgentContext",
    "AgentResult",
    "Blackboard",
    "Budget",
    "ExecutionReport",
    "HybridExecutor",
    "MasterOrchestrator",
    "OrchestratorPlan",
    "OrchestratorPlanStep",
    "Plan",
    "PlanStep",
    "Reevaluation",
    "Supervisor",
    "Task",
    "TaskGraph",
    "TaskKind",
    "TaskState",
]

# Tier 0: agents runtime → VCPU farm adapter (new file, additive).
from .runtime_vcpu import RuntimeVCPUAdapter

__all__ += ["RuntimeVCPUAdapter"]

# DB agent: the dedicated agent that owns all database writes (new file,
# additive). The write agents underneath it is in storage.db; this module
# gives it a lifecycle, supervision, and an identity.
__all__ += [
    "DbAgent",
    "get_db_agent",
    "set_db_agent",
    "start_db_agent",
    "stop_db_agent",
]

# GROUPS Tier 0 — runtime profile envelope + autoscale (new file, additive).
from .runtime_profile import (
    RuntimeProfileManager,
    autoscale,
    hybrid_kwargs,
    process_workers,
    shed_level,
    thread_workers,
    workers_for,
)

__all__ += [
    "RuntimeProfileManager",
    "autoscale",
    "hybrid_kwargs",
    "process_workers",
    "shed_level",
    "thread_workers",
    "workers_for",
]
