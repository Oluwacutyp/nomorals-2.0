"""Wave 84: the Workspace — the machine's virtual CPU farm.

* :mod:`~nomorals.core.profile` (moved from here; this module re-exports it) — environment detection
  (termux/mobile/pc/vps/workstation) with per-profile VCPU envelopes;
* :mod:`~nomorals.workspace.vcpu` — VirtualCPU: one independent
  execution engine (own queue, own context, status, pause/resume);
* :mod:`~nomorals.workspace.workspace` — Workspace: registry,
  affinity-aware dispatch, autoscaling, observability.
"""
from ..core.profile import (EnvironmentProfile, cpu_count, detect_profile,
                      known_profiles, memory_mb, resolve_profile)
from .vcpu import KINDS, VcpuStatus, VirtualCPU
from .workspace import Workspace, build_workspace

__all__ = [
    "EnvironmentProfile",
    "Workspace",
    "VirtualCPU",
    "VcpuStatus",
    "KINDS",
    "build_workspace",
    "cpu_count",
    "detect_profile",
    "known_profiles",
    "memory_mb",
    "resolve_profile",
]

# Tier 3: remote VCPUs — one farm across phone/laptop/workstation/Kaggle GPU.
from .remote_vcpu import RemoteFarm, RemoteResult, RemoteWorker

__all__ += ["RemoteFarm", "RemoteResult", "RemoteWorker"]

# vCPU spawning round, phase 1: boxes, process workers, hub transport,
# conversation routing — the core engine (see spawn.py).
from .spawn import (
    Box,
    BoxFarm,
    BoxRegistry,
    ConversationRouter,
    HubEnvelopeRunner,
    LocalProcessPool,
    TaskEnvelope,
    capacity_from_profile,
    execute_envelope,
    make_remote_farm_runner,
    poll_and_execute,
    register_envelope_handler,
)

__all__ += [
    "Box",
    "BoxFarm",
    "BoxRegistry",
    "ConversationRouter",
    "HubEnvelopeRunner",
    "LocalProcessPool",
    "TaskEnvelope",
    "capacity_from_profile",
    "execute_envelope",
    "make_remote_farm_runner",
    "poll_and_execute",
    "register_envelope_handler",
]

# Wave 11D spine department organ.
from .department import (  # noqa: E402
    capability_matrix as workspace_capability_matrix,
    department_status as workspace_department_status,
    health as workspace_department_health,
    qa_self_check as workspace_qa_self_check,
    record_workspace_outcome,
    speed_proof as workspace_speed_proof,
)

__all__ += [
    "workspace_capability_matrix", "workspace_department_status",
    "workspace_department_health", "workspace_qa_self_check",
    "record_workspace_outcome", "workspace_speed_proof",
]
