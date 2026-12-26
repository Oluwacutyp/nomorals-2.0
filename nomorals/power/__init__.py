"""Battery/thermal/degradation-aware scheduling.

Layer L5. Wraps :class:`nomorals.os.resources.ResourceManager` (which does
the actual sampling; pinned L5, slice 114, so the power organ imports
it at the same layer — the monitor itself still takes the sampler
injected, never imported) and :class:`nomorals.storage.queue.WorkQueue` (which does the durable
queuing).

Three power classes: ``light`` always flows; ``medium`` flows while
degradation is mild (level <= 1); ``heavy`` flows only at degradation
level 0 with a clean advisory.  Tasks also carry a tier
(``critical`` | ``important`` | ``background`` | ``bulk``) shed
bottom-up by the degradation ladder, and an optional subsystem budget
(``llm``, ``media``, ``scheduler``, ...) gating admission.  Deferred
work waits durably — nothing is dropped, just deferred with jittered
exponential backoff.
"""

from __future__ import annotations

from .backoff import STRATEGIES, BackoffPolicy
from .config import power_config, scheduler_kwargs, tick_spec
from .energy import BASE_WATTS, WATTS_PER_MEM_MB, EnergyLedger
from .errors import (
    InvalidPowerSpecError,
    PowerBudgetExhaustedError,
    PowerConstrainedError,
    PowerError,
    PowerSamplerUnavailableError,
    TaskDeferredError,
)
from .jobs import (
    POWER_JOB,
    POWER_TOOL,
    default_db_path,
    ensure_power_tick_job,
    run_power_tick_once,
    shared_scheduler,
)
from .monitor import (
    DEGRADATION_TIERS,
    SYSFS_POWER_SUPPLY,
    SYSFS_THERMAL,
    THERMAL_BANDS,
    PowerMonitor,
    PowerStatus,
    local_sampler,
)
from .scheduler import (
    CONSTRAINT_KEYS,
    HEAVY_TOPIC,
    LIGHT_TOPIC,
    MEDIUM_TOPIC,
    POWER_CLASSES,
    TASK_TIERS,
    PowerAwareScheduler,
    PowerTask,
)
from .telemetry import emit_event

__all__ = [
    "PowerError",
    "TaskDeferredError",
    "PowerConstrainedError",
    "PowerBudgetExhaustedError",
    "PowerSamplerUnavailableError",
    "InvalidPowerSpecError",
    "BackoffPolicy",
    "STRATEGIES",
    "EnergyLedger",
    "BASE_WATTS",
    "WATTS_PER_MEM_MB",
    "PowerMonitor",
    "PowerStatus",
    "local_sampler",
    "SYSFS_POWER_SUPPLY",
    "SYSFS_THERMAL",
    "THERMAL_BANDS",
    "DEGRADATION_TIERS",
    "PowerAwareScheduler",
    "PowerTask",
    "LIGHT_TOPIC",
    "MEDIUM_TOPIC",
    "HEAVY_TOPIC",
    "POWER_CLASSES",
    "TASK_TIERS",
    "CONSTRAINT_KEYS",
    "emit_event",
    "power_config",
    "scheduler_kwargs",
    "tick_spec",
    "POWER_JOB",
    "POWER_TOOL",
    "default_db_path",
    "ensure_power_tick_job",
    "run_power_tick_once",
    "shared_scheduler",
]


# -- department corporation surface (lazy: importing the package
# must stay cheap; lanes/learning organ loads on first use) --
_DEPARTMENT_NAMES = (
    "CAPABILITIES", "SPECIALISTS", "TOOL_SPEC", "PowerPipeline",
    "capability_matrix", "department_status", "dispatch_many",
    "doctor", "health", "learning_stats", "metrics", "power_sizing",
    "qa_self_check", "record_power_outcome", "run_power_department",
    "self_test", "specialist_registry", "speed_proof",
    "synthetic_monitor", "synthetic_scheduler", "synthetic_status",
)
__all__ += list(_DEPARTMENT_NAMES)


def __getattr__(name: str):
    """Lazy department surface (PEP 562)."""
    if name in _DEPARTMENT_NAMES:
        from . import department as _department

        return getattr(_department, name)
    raise AttributeError(
        f"module {__name__!r} has no attribute {name!r}")
