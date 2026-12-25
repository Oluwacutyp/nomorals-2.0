"""vCPU spawning — phase 1 core engine (boxes, process workers, routing).

Terminology (deliberate, to avoid the repo's existing collision):

* ``VirtualCPU`` (``nomorals.workspace.vcpu``) is an **in-process worker
  thread**.  This module never reuses that name for anything else.
* A **Box** is a *machine* — this box, a laptop, a phone, a cloud host.
  A box carries a capacity envelope from :mod:`nomorals.core.profile`
  (the machine profile, NOT a per-person profile — see the 2026-12-13
  user correction), a reachability/presence state, and a credential
  *reference* (a vault service name, never credential material).
* A **spawned vCPU** on a box is worker compute: a real OS process
  (``multiprocessing``, ``spawn`` context — safe on Windows and Linux,
  real parallelism past the GIL for CPU work) for a local box, or a
  serializable task envelope sent over the hub-HTTP mesh transport
  for a remote box.  The transport fills the designed-but-unfilled
  ``runner=`` injection point of :class:`nomorals.workspace.remote_vcpu.RemoteFarm`.

What lives here:

* :class:`Box` / :class:`BoxRegistry` — durable box inventory on top of
  the mesh :class:`~nomorals.mesh.node.NodeRegistry` shape (same
  ready → suspect → gone presence, same label selectors), stored in
  SQLite so registrations survive restarts (unlike the in-memory
  ``RemoteFarm`` workers).  Boxes that have checked in sync both ways
  with mesh nodes; boxes that are provisionable-but-offline are held
  here with state ``unknown``/``off`` until they check in.
* :class:`TaskEnvelope` — the only thing that ever crosses a process
  or network boundary: ``task_type`` + JSON payload + a *handler name*,
  never a live callable (callables cannot cross a network, and the
  census showed ``RemoteFarm.submit`` passing them is exactly why the
  remote farm has no real transport).  Handlers are module-level
  functions looked up by name on the far side.
* :class:`LocalProcessPool` — on-demand worker processes on a local
  box, with a watchdog copied from the pump watchdog
  (``agents/partner/runtime.py``): stall detection, replacement, and
  re-queue.  Unlike threads, a wedged *process* can actually be
  terminated and replaced — that is the structural fix the pump
  watchdog could not do (abandon-only for threads).
* :class:`HubEnvelopeRunner` — the hub-HTTP transport runner for
  remote boxes, built on :class:`~nomorals.mesh.tasks.MeshTasks`
  (durable leased JSON queue + ``wait_for_result``).  Fills
  ``RemoteFarm``'s ``runner=`` slot via :func:`make_remote_farm_runner`.
* :class:`BoxFarm` — one farm over all boxes: spawn/scale/shed.
  A box that goes away sheds its conversations cleanly to other boxes
  (re-queue, never silently drop; work with nowhere to go is *parked*,
  not dropped, and retried when a box appears).
* :class:`ConversationRouter` — chat turns routed to farm workers
  with capacity, preserving the per-chat FIFO invariant (one active
  turn per chat, strictly in order) and the owner lane.  In-process
  callables run on the thread farm (same process, same thread-safety
  as today's chat pool); anything crossing a process/network boundary
  must be a :class:`TaskEnvelope`.

Open questions from the census, answered here in code:

* **Brain shared-state thread-safety / DB single-writer contention:**
  the router does NOT move a live brain turn across a process
  boundary.  In-process mode is threads in the same process (exactly
  what the chat pool already does).  Process/remote mode only accepts
  serializable envelopes whose handlers run with no shared brain and
  no access to the main SQLite writer — enforced by
  :func:`probe_serializable` and by the envelope handler registry.
  A handler that needs the DB must open its own connection.
* **Picklability:** :func:`probe_picklable` / :func:`probe_serializable`
  (the ``HybridExecutor`` up-front probe pattern) — anything that
  fails the probe is refused with a clear error instead of failing
  mid-flight on the far side.

Safety / observability wiring (census C §4 — ``workspace/`` previously
had zero calls into any of it):

* worker death / spawn failure / stall →
  ``record_failure("workspace.vcpu_spawn.<name>", exc)`` (failure
  ledger) + ``error_system.record_error("workspace.vcpu_spawn", ...)``
  + ``error_system.heartbeat("workspace.vcpu_spawn", ok)`` — all
  best-effort / fail-open, never breaking the work itself.
* reply latency is measured here for the first time anywhere:
  :class:`ConversationRouter` records queue-wait + run time into the
  ``core/observability`` :data:`global_metrics` (turn-latency
  histogram + counters + queue-depth gauges).

Limits follow :mod:`nomorals.core.limits`: ``0 = unlimited``, read at
call time via :func:`~nomorals.core.limits.env_limit` /
:func:`~nomorals.core.limits.env_float`.  No hard caps anywhere in
this module; every bound has an env knob with unlimited as default
except the protective stall watchdog, which accepts ``0 = off``.
The ``0 = auto-tune`` sentinel in ``runtune``'s vcpu fields is NOT
reused here: an unlimited max is a separate knob
(``NM_VCPU_SPAWN_MAX_WORKERS``) checked before any envelope clamp.
"""
from __future__ import annotations

import json
import multiprocessing as _mp
import os
import pickle
import queue as _queue
import threading
import time
from concurrent.futures import Future
from dataclasses import dataclass, field
from typing import Any, Callable

from ..core.ids import new_id
from ..core.limits import env_float, env_limit
from ..core.logging_setup import get_logger
from ..core.profile import ENVELOPES, resolve_profile
from ..storage.db import Database

__all__ = [
    "Box",
    "BoxRegistry",
    "TaskEnvelope",
    "execute_envelope",
    "register_callable",
    "register_envelope_handler",
    "probe_picklable",
    "probe_serializable",
    "LocalProcessPool",
    "HubEnvelopeRunner",
    "make_remote_farm_runner",
    "poll_and_execute",
    "BoxFarm",
    "ConversationRouter",
    "box_credential_service",
    "store_box_credential",
    "load_box_credential",
    "spawn_metrics",
    "spawn_metrics_summary",
    "spawn_prometheus",
    "SPAWN_TASK_TYPE",
    "BOX_STATES",
    "capacity_from_profile",
]

_log = get_logger(__name__)

#: mesh task type carrying a spawn envelope over the hub / mesh queue.
SPAWN_TASK_TYPE = "vcpu.spawn"

#: box lifecycle states.  ``unknown`` = registered but never seen;
#: ``off`` = known to be down; ``on`` = up (presence refines it);
#: ``provisioning`` = being set up, not yet usable for work.
BOX_STATES = ("unknown", "off", "on", "provisioning")

#: presence horizons (seconds), mirroring mesh/node.py.
_STALE_AFTER = 120.0
_PRUNE_AFTER = 1200.0

_BOX_TABLE = "spawn_boxes"
_BOX_DDL = f"""
CREATE TABLE IF NOT EXISTS {_BOX_TABLE} (
    box_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'local',
    state TEXT NOT NULL DEFAULT 'unknown',
    platform TEXT NOT NULL DEFAULT '',
    profile_kind TEXT NOT NULL DEFAULT '',
    cpu INTEGER NOT NULL DEFAULT 0,
    memory_mb INTEGER NOT NULL DEFAULT 0,
    min_vcpus INTEGER NOT NULL DEFAULT 0,
    target_vcpus INTEGER NOT NULL DEFAULT 0,
    max_vcpus INTEGER NOT NULL DEFAULT 0,
    gpu INTEGER NOT NULL DEFAULT 0,
    cloud TEXT NOT NULL DEFAULT 'none',
    host TEXT NOT NULL DEFAULT '',
    hub_url TEXT NOT NULL DEFAULT '',
    node_id TEXT NOT NULL DEFAULT '',
    capabilities TEXT NOT NULL DEFAULT '[]',
    labels TEXT NOT NULL DEFAULT '{{}}',
    credential_service TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL DEFAULT 0,
    last_seen REAL NOT NULL DEFAULT 0,
    updated_at REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_spawn_boxes_state
    ON {_BOX_TABLE}(state, last_seen);
"""


# ── knobs (0 = unlimited / off, read at call time) ───────────────────────

def max_workers_limit() -> int:
    """``NM_VCPU_SPAWN_MAX_WORKERS`` — cap on spawned worker processes
    per box.  0 = unlimited (default)."""
    return env_limit("NM_VCPU_SPAWN_MAX_WORKERS", 0)


def chat_farm_max_vcpus() -> int:
    """``NM_CHAT_FARM_MAX_VCPUS`` — cap on farm growth driven by chat
    queue pressure (the router growing the Workspace past its profile
    envelope so a backlog of concurrent chats cannot occupy the whole
    farm). 0 = unlimited (default)."""
    return env_limit("NM_CHAT_FARM_MAX_VCPUS", 0)


def chat_overtake_enabled() -> bool:
    """``NM_CHAT_OVERTAKE`` — an owner command (or a cheap
    deterministic command) jumps ahead of queued non-command turns in
    its lane. Default on; 0/off/no/false disables."""
    return os.environ.get("NM_CHAT_OVERTAKE", "1").strip().lower() \
        not in {"0", "off", "no", "false"}


def chat_sender_lanes_enabled() -> bool:
    """``NM_CHAT_SENDER_LANES`` — turns serialize per (chat, sender)
    instead of per chat, so different users in one group run in
    parallel instead of one-for-one behind each other. Default on;
    0/off/no/false restores strict per-chat FIFO."""
    return os.environ.get("NM_CHAT_SENDER_LANES", "1").strip().lower() \
        not in {"0", "off", "no", "false"}


def chat_coalesce_enabled() -> bool:
    """``NM_CHAT_COALESCE`` — a hot same-sender burst in one lane
    (consecutive non-command turns) runs as ONE turn: every message
    is understood + recorded, one brain turn answers the discussion.
    Default on; 0/off/no/false disables (each message gets its own
    turn, as before)."""
    return os.environ.get("NM_CHAT_COALESCE", "1").strip().lower() \
        not in {"0", "off", "no", "false"}


def chat_intake_queue_max() -> int:
    """``NM_CHAT_INTAKE_QUEUE_MAX`` — when the router's queued turns
    exceed this, intake slows (the submitting thread waits briefly)
    instead of dropping anything. 0 = unlimited/off (default)."""
    return env_limit("NM_CHAT_INTAKE_QUEUE_MAX", 0)


def max_boxes_limit() -> int:
    """``NM_VCPU_SPAWN_MAX_BOXES`` — cap on registered boxes.
    0 = unlimited (default)."""
    return env_limit("NM_VCPU_SPAWN_MAX_BOXES", 0)


def queue_max_limit() -> int:
    """``NM_VCPU_SPAWN_QUEUE_MAX`` — cap on queued envelopes per pool.
    0 = unlimited (default).  When hit, submit raises instead of
    growing the queue without bound (backpressure, not a silent drop)."""
    return env_limit("NM_VCPU_SPAWN_QUEUE_MAX", 0)


def stall_seconds() -> float:
    """``NM_VCPU_SPAWN_STALL_S`` — a worker task running longer than
    this is declared stalled: the process is terminated and replaced
    and the envelope re-queued.  Default 600 s (same class as the pump
    watchdog's 600 s — a tool loop alone may run 300 s).  0 = off."""
    return env_float("NM_VCPU_SPAWN_STALL_S", 600.0)


def watchdog_interval_seconds() -> float:
    """``NM_VCPU_SPAWN_WATCHDOG_INTERVAL_S`` — watchdog sweep period.
    Default 10 s (same as the pump watchdog)."""
    return env_float("NM_VCPU_SPAWN_WATCHDOG_INTERVAL_S", 10.0) or 10.0


# ── failure-ledger / EI hooks (fail-open, like all telemetry) ────────────

def _record_failure(site: str, exc: BaseException) -> None:
    try:
        from ..storage.failures import record_failure
        record_failure(site, exc)
    except Exception:  # noqa: BLE001 - ledger must never break work
        _log.debug("record_failure failed for %s", site, exc_info=True)


def _record_error(exc: BaseException, context: dict[str, Any] | None = None) -> None:
    try:
        from ..core import error_system
        error_system.record_error("workspace.vcpu_spawn", exc, context or {})
    except Exception:  # noqa: BLE001
        _log.debug("record_error failed", exc_info=True)


def _heartbeat(ok: bool) -> None:
    try:
        from ..core import error_system
        error_system.heartbeat("workspace.vcpu_spawn", ok)
    except Exception:  # noqa: BLE001
        pass


def spawn_metrics():
    """The shared observability metrics registry (first real consumer
    of ``core/observability.py`` — reply latency lives here)."""
    from ..core.observability import global_metrics
    return global_metrics


def spawn_metrics_summary() -> dict[str, Any]:
    """Reply-latency + queue-wait percentiles from the shared
    registry, in one dict for chat/CLI/tool surfaces. Empty
    histograms report zeros — no traffic yet is a fact, not an
    error."""
    metrics = spawn_metrics()
    snap = metrics.snapshot()
    hists = snap.get("histograms", {})
    counters = snap.get("counters", {})
    out: dict[str, Any] = {
        "turn_seconds": hists.get("vcpu_spawn_turn_seconds", {}),
        "turn_queue_wait_seconds": hists.get(
            "vcpu_spawn_turn_queue_wait_seconds", {}),
        "turn_seconds_by_kind": {
            kind: hists.get(f"vcpu_spawn_turn_seconds_{kind}", {})
            for kind in ("command", "media", "text", "pump")},
        "turn_queue_wait_seconds_by_kind": {
            kind: hists.get(f"vcpu_spawn_turn_queue_wait_seconds_{kind}", {})
            for kind in ("command", "media", "text", "pump")},
        "turns_total": counters.get("vcpu_spawn_turns_total", 0),
        "overtakes_total": counters.get(
            "vcpu_spawn_turn_overtakes_total", 0),
        "tasks_total": counters.get("vcpu_spawn_tasks_total", 0),
        "workers": metrics.get("vcpu_spawn_workers"),
        "chat_queue_depth": metrics.get("vcpu_spawn_chat_queue_depth"),
    }
    return out


def spawn_prometheus() -> str:
    """Prometheus exposition of the ``vcpu_spawn_*`` metrics only
    (the exporter in ``core/observability.py`` covers the whole
    registry; this is the spawn slice surfaces render)."""
    metrics = spawn_metrics()
    lines = [ln for ln in metrics.as_prometheus().splitlines()
             if "vcpu_spawn" in ln]
    return "\n".join(lines) + ("\n" if lines else "")


# ── capacity from the machine profile ─────────────────────────────────────

def capacity_from_profile(kind: str = "", *, cpu: int | None = None,
                          mem_mb: int | None = None,
                          system: str | None = None,
                          machine: str | None = None) -> dict[str, Any]:
    """Per-box capacity from the *machine* profile
    (:mod:`nomorals.core.profile`): kind, cpu, memory, the
    ``(min, target, max)`` vCPU envelope, gpu, cloud.  ``kind=""``
    detects the local machine; a known kind pins that envelope while
    still carrying detected cpu/memory.  This is the profile-aware
    runtime — machine identification, not per-person profiles."""
    prof = resolve_profile(kind, cpu=cpu, mem_mb=mem_mb, system=system,
                           machine=machine)
    return {
        "profile_kind": prof.kind,
        "cpu": prof.cpu,
        "memory_mb": prof.memory_mb,
        "min_vcpus": prof.min_vcpus,
        "target_vcpus": prof.target_vcpus,
        "max_vcpus": prof.max_vcpus,
        "gpu": bool(getattr(prof.gpu, "available", False)),
        "cloud": prof.cloud,
        "detail": prof.detail,
    }


def _envelope_for_kind(kind: str) -> tuple[int, int, int]:
    return ENVELOPES.get((kind or "").strip().lower(), ENVELOPES["pc"])


# ── Box + registry ────────────────────────────────────────────────────────

@dataclass
class Box:
    """One machine in the spawn fleet.

    ``credential_service`` names the vault service holding this box's
    credential (``box:<box_id>``) — it is a *reference only*.  No
    credential material is ever stored on a Box, in its labels/info,
    or in the registry table (the ``ssh_socks`` KV-JSON counter-example
    is exactly what not to do).
    """
    box_id: str
    name: str
    kind: str = "local"          # local | hub | mesh
    state: str = "unknown"       # see BOX_STATES
    platform: str = ""           # termux | linux | darwin | windows | android
    profile_kind: str = ""
    cpu: int = 0
    memory_mb: int = 0
    min_vcpus: int = 0
    target_vcpus: int = 0
    max_vcpus: int = 0
    gpu: bool = False
    cloud: str = "none"
    host: str = ""
    hub_url: str = ""
    node_id: str = ""            # mesh node id, when the box checked in
    capabilities: list[str] = field(default_factory=list)
    labels: dict[str, str] = field(default_factory=dict)
    credential_service: str = ""
    created_at: float = 0.0
    last_seen: float = 0.0
    updated_at: float = 0.0

    def presence(self, stale_after: float = _STALE_AFTER,
                 prune_after: float = _PRUNE_AFTER) -> str:
        """ready | suspect | gone — the mesh three-state model."""
        age = time.time() - self.last_seen
        if self.last_seen <= 0:
            return "gone"
        if age <= stale_after:
            return "ready"
        if age <= prune_after:
            return "suspect"
        return "gone"

    def is_ready(self) -> bool:
        return self.state == "on" and self.presence() == "ready"

    def matches(self, capabilities: list[str] | None = None,
                labels: dict[str, str] | None = None) -> bool:
        """Kubernetes nodeSelector semantics, as in MeshNode.matches."""
        if capabilities and not all(c in self.capabilities for c in capabilities):
            return False
        if labels and not all(
                str(self.labels.get(k)) == str(v) for k, v in labels.items()):
            return False
        return True

    def capacity(self) -> dict[str, Any]:
        return {
            "profile_kind": self.profile_kind,
            "cpu": self.cpu,
            "memory_mb": self.memory_mb,
            "min_vcpus": self.min_vcpus,
            "target_vcpus": self.target_vcpus,
            "max_vcpus": self.max_vcpus,
            "gpu": self.gpu,
            "cloud": self.cloud,
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "box_id": self.box_id, "name": self.name, "kind": self.kind,
            "state": self.state, "platform": self.platform,
            "profile_kind": self.profile_kind, "cpu": self.cpu,
            "memory_mb": self.memory_mb, "min_vcpus": self.min_vcpus,
            "target_vcpus": self.target_vcpus, "max_vcpus": self.max_vcpus,
            "gpu": self.gpu, "cloud": self.cloud, "host": self.host,
            "hub_url": self.hub_url, "node_id": self.node_id,
            "capabilities": list(self.capabilities),
            "labels": dict(self.labels),
            "credential_service": self.credential_service,
            "presence": self.presence(),
            "created_at": self.created_at, "last_seen": self.last_seen,
            "updated_at": self.updated_at,
        }

    def describe(self) -> str:
        glyph = {"ready": "●", "suspect": "◐", "gone": "○"}[self.presence()]
        caps = ",".join(self.capabilities) if self.capabilities else "—"
        return (f"{glyph} {self.name} [{self.box_id[:8]}] ({self.platform or '?'}) "
                f"state={self.state} · {self.presence()} · "
                f"profile={self.profile_kind or '?'} "
                f"vcpus {self.min_vcpus}-{self.target_vcpus}-{self.max_vcpus} "
                f"· caps: {caps}")


def _box_from_row(row: Any) -> Box:
    def _jmap(raw: Any, default: Any) -> Any:
        try:
            parsed = json.loads(raw) if isinstance(raw, str) else raw
        except (ValueError, TypeError):
            return default
        return parsed if isinstance(parsed, dict) else default
    caps = row["capabilities"]
    try:
        caps_list = json.loads(caps) if caps else []
    except (ValueError, TypeError):
        caps_list = []
    return Box(
        box_id=row["box_id"], name=row["name"], kind=row["kind"],
        state=row["state"], platform=row["platform"],
        profile_kind=row["profile_kind"], cpu=int(row["cpu"] or 0),
        memory_mb=int(row["memory_mb"] or 0),
        min_vcpus=int(row["min_vcpus"] or 0),
        target_vcpus=int(row["target_vcpus"] or 0),
        max_vcpus=int(row["max_vcpus"] or 0),
        gpu=bool(row["gpu"]), cloud=row["cloud"], host=row["host"],
        hub_url=row["hub_url"], node_id=row["node_id"],
        capabilities=[str(c) for c in (caps_list or [])],
        labels={str(k): str(v) for k, v in _jmap(row.get("labels"), {}).items()},
        credential_service=row["credential_service"],
        created_at=float(row["created_at"] or 0),
        last_seen=float(row["last_seen"] or 0),
        updated_at=float(row["updated_at"] or 0),
    )


class BoxRegistry:
    """Durable registry of boxes (machines that can host spawned vCPUs).

    Backed by SQLite (same :class:`~nomorals.storage.db.Database` the
    mesh ``NodeRegistry`` uses), so registrations survive restarts —
    unlike the in-memory ``RemoteFarm`` workers.  A registry can be
    built on the same Database as a ``NodeRegistry`` and the two stay
    in sync via :meth:`sync_from_mesh_node` /
    :meth:`sync_to_mesh`.
    """

    def __init__(self, db: Database) -> None:
        self.db = db
        self.db.executescript(_BOX_DDL)

    # ── registration ────────────────────────────────────────────────
    def register(self, name: str, *, box_id: str | None = None,
                 kind: str = "local", state: str = "unknown",
                 platform: str = "", profile_kind: str = "",
                 cpu: int = 0, memory_mb: int = 0,
                 min_vcpus: int = 0, target_vcpus: int = 0,
                 max_vcpus: int = 0, gpu: bool = False,
                 cloud: str = "none", host: str = "",
                 hub_url: str = "", node_id: str = "",
                 capabilities: list[str] | None = None,
                 labels: dict[str, str] | None = None,
                 credential_service: str = "",
                 capacity: dict[str, Any] | None = None) -> Box:
        """Register a box (idempotent by box_id).  ``capacity`` — a
        :func:`capacity_from_profile` dict — fills the envelope fields
        when they are not given explicitly.  Raises ``ValueError`` on
        an unknown kind/state, ``RuntimeError`` when the box cap
        (``NM_VCPU_SPAWN_MAX_BOXES``, 0 = unlimited) is hit by a *new*
        box."""
        kind = (kind or "local").strip().lower()
        if kind not in ("local", "hub", "mesh"):
            raise ValueError(f"unknown box kind {kind!r}; expected local|hub|mesh")
        state = (state or "unknown").strip().lower()
        if state not in BOX_STATES:
            raise ValueError(f"unknown box state {state!r}; expected {BOX_STATES}")
        if capacity:
            profile_kind = profile_kind or str(capacity.get("profile_kind") or "")
            cpu = cpu or int(capacity.get("cpu") or 0)
            memory_mb = memory_mb or int(capacity.get("memory_mb") or 0)
            min_vcpus = min_vcpus or int(capacity.get("min_vcpus") or 0)
            target_vcpus = target_vcpus or int(capacity.get("target_vcpus") or 0)
            max_vcpus = max_vcpus or int(capacity.get("max_vcpus") or 0)
            gpu = bool(gpu or capacity.get("gpu"))
            cloud = cloud if cloud != "none" else str(capacity.get("cloud") or "none")
        if profile_kind and not (min_vcpus or target_vcpus or max_vcpus):
            lo, mid, hi = _envelope_for_kind(profile_kind)
            min_vcpus, target_vcpus, max_vcpus = lo, mid, hi
        bid = box_id or new_id()
        now = time.time()
        existing = self.get(bid)
        if existing is not None:
            self.db.execute(
                f"""UPDATE {_BOX_TABLE} SET name=?, kind=?, state=?,
                    platform=?, profile_kind=?, cpu=?, memory_mb=?,
                    min_vcpus=?, target_vcpus=?, max_vcpus=?, gpu=?,
                    cloud=?, host=?, hub_url=?, node_id=?,
                    capabilities=?, labels=?, credential_service=?,
                    last_seen=?, updated_at=? WHERE box_id=?""",
                (name, kind, state, platform, profile_kind, cpu, memory_mb,
                 min_vcpus, target_vcpus, max_vcpus, int(bool(gpu)), cloud,
                 host, hub_url, node_id,
                 json.dumps(list(capabilities or [])),
                 json.dumps({str(k): str(v) for k, v in (labels or {}).items()}),
                 credential_service, now, now, bid))
            return self.get(bid)  # type: ignore[return-value]
        cap = max_boxes_limit()
        if cap and len(self.list_all()) >= cap:
            raise RuntimeError(
                f"box limit reached ({cap}); set NM_VCPU_SPAWN_MAX_BOXES=0 "
                "for unlimited")
        self.db.insert(_BOX_TABLE, {
            "box_id": bid, "name": name, "kind": kind, "state": state,
            "platform": platform, "profile_kind": profile_kind,
            "cpu": cpu, "memory_mb": memory_mb,
            "min_vcpus": min_vcpus, "target_vcpus": target_vcpus,
            "max_vcpus": max_vcpus, "gpu": int(bool(gpu)), "cloud": cloud,
            "host": host, "hub_url": hub_url, "node_id": node_id,
            "capabilities": json.dumps(list(capabilities or [])),
            "labels": json.dumps({str(k): str(v) for k, v in (labels or {}).items()}),
            "credential_service": credential_service,
            "created_at": now, "last_seen": now if state == "on" else 0.0,
            "updated_at": now,
        })
        _log.info("box registered: %s (%s) kind=%s", bid, name, kind)
        return self.get(bid)  # type: ignore[return-value]

    def register_local_box(self, name: str = "local", *,
                           box_id: str | None = None) -> Box:
        """Register *this* machine, capacity detected from it."""
        cap = capacity_from_profile()
        import platform as _platform
        return self.register(
            name, box_id=box_id, kind="local", state="on",
            platform=_platform.system().lower(), capacity=cap,
            capabilities=["cpu", "io"] + (["gpu"] if cap["gpu"] else []),
            labels={"profile": cap["profile_kind"], "cloud": cap["cloud"]})

    # ── lookup / presence ───────────────────────────────────────────
    def get(self, box_id: str) -> Box | None:
        row = self.db.query_one(
            f"SELECT * FROM {_BOX_TABLE} WHERE box_id=?", (box_id,))
        return _box_from_row(row) if row else None

    def get_by_node(self, node_id: str) -> Box | None:
        row = self.db.query_one(
            f"SELECT * FROM {_BOX_TABLE} WHERE node_id=?", (node_id,))
        return _box_from_row(row) if row else None

    def list_all(self) -> list[Box]:
        rows = self.db.query(
            f"SELECT * FROM {_BOX_TABLE} ORDER BY last_seen DESC")
        return [_box_from_row(r) for r in rows]

    def list_ready(self, capabilities: list[str] | None = None,
                   labels: dict[str, str] | None = None) -> list[Box]:
        """Boxes that are on and fresh, optionally selector-matched.
        Freshest heartbeat first."""
        return [b for b in self.list_all()
                if b.is_ready() and b.matches(capabilities, labels)]

    def list_suspect(self) -> list[Box]:
        return [b for b in self.list_all() if b.presence() == "suspect"]

    def heartbeat(self, box_id: str, info: dict[str, Any] | None = None) -> Box:
        """Record a heartbeat; refreshes capacity from ``info`` when it
        carries profile fields.  Raises ``KeyError`` for unknown boxes."""
        box = self.get(box_id)
        if box is None:
            raise KeyError(f"unknown box: {box_id}")
        now = time.time()
        updates: dict[str, Any] = {"last_seen": now, "updated_at": now,
                                    "state": "on"}
        if info:
            for key in ("profile_kind", "platform", "cloud", "host"):
                if info.get(key):
                    updates[key] = info[key]
            for key in ("cpu", "memory_mb", "min_vcpus", "target_vcpus",
                        "max_vcpus"):
                if info.get(key) is not None:
                    updates[key] = int(info[key])
            if info.get("gpu") is not None:
                updates["gpu"] = int(bool(info["gpu"]))
        sets = ", ".join(f"{k}=?" for k in updates)
        self.db.execute(f"UPDATE {_BOX_TABLE} SET {sets} WHERE box_id=?",
                        (*updates.values(), box_id))
        return self.get(box_id)  # type: ignore[return-value]

    def set_state(self, box_id: str, state: str) -> Box:
        if state not in BOX_STATES:
            raise ValueError(f"unknown box state {state!r}")
        if self.get(box_id) is None:
            raise KeyError(f"unknown box: {box_id}")
        self.db.execute(
            f"UPDATE {_BOX_TABLE} SET state=?, updated_at=? WHERE box_id=?",
            (state, time.time(), box_id))
        return self.get(box_id)  # type: ignore[return-value]

    def remove(self, box_id: str) -> bool:
        cur = self.db.execute(
            f"DELETE FROM {_BOX_TABLE} WHERE box_id=?", (box_id,))
        return cur.rowcount > 0

    def prune(self, prune_after: float = _PRUNE_AFTER) -> int:
        """Delete boxes silent past the gone horizon.  Returns rows
        removed.  Never prunes a box that never checked in but is
        explicitly ``provisioning`` — it may simply not exist yet."""
        cutoff = time.time() - prune_after
        cur = self.db.execute(
            f"DELETE FROM {_BOX_TABLE} WHERE last_seen > 0 AND last_seen < ? "
            "AND state != 'provisioning'", (cutoff,))
        return cur.rowcount

    # ── mesh sync ───────────────────────────────────────────────────
    def sync_from_mesh_node(self, node: Any) -> Box:
        """A mesh node that checked in becomes (or refreshes) a box.
        The mesh node id is kept as ``node_id`` so the two registries
        stay joined; capacity comes from the node's ``info`` when it
        carries profile fields, else the node's platform labels."""
        info = dict(getattr(node, "info", None) or {})
        labels = dict(getattr(node, "labels", None) or {})
        caps = list(getattr(node, "capabilities", None) or [])
        existing = self.get_by_node(node.node_id)
        box_id = existing.box_id if existing else None
        profile_kind = str(info.get("profile_kind") or labels.get("profile") or "")
        return self.register(
            node.name, box_id=box_id, kind="mesh", state="on",
            platform=node.platform, profile_kind=profile_kind,
            node_id=node.node_id, capabilities=caps, labels=labels,
            cpu=int(info.get("cpu") or 0),
            memory_mb=int(info.get("memory_mb") or 0),
            min_vcpus=int(info.get("min_vcpus") or 0),
            target_vcpus=int(info.get("target_vcpus") or 0),
            max_vcpus=int(info.get("max_vcpus") or 0),
            gpu=bool(info.get("gpu", False)),
            cloud=str(info.get("cloud") or "none"),
            host=str(info.get("host") or ""))

    def sync_to_mesh(self, registry: Any) -> Any:
        """Publish ready boxes into a mesh ``NodeRegistry`` (best
        effort per box; a box with no node_id gets one minted from its
        box_id).  Returns the registry.  Credential references are
        never copied into mesh labels/info (plaintext on the wire)."""
        for box in self.list_all():
            node_id = box.node_id or f"box-{box.box_id}"
            try:
                registry.register(
                    box.name, platform=box.platform or "linux",
                    capabilities=list(box.capabilities),
                    node_id=node_id,
                    labels={**dict(box.labels),
                            "box": box.box_id,
                            "profile": box.profile_kind or ""})
                if box.node_id != node_id:
                    self.db.execute(
                        f"UPDATE {_BOX_TABLE} SET node_id=? WHERE box_id=?",
                        (node_id, box.box_id))
            except Exception:  # noqa: BLE001 - one bad box must not stop sync
                _log.debug("sync_to_mesh failed for %s", box.box_id, exc_info=True)
        return registry

    def status(self) -> dict[str, Any]:
        boxes = self.list_all()
        return {
            "boxes": len(boxes),
            "ready": sum(1 for b in boxes if b.is_ready()),
            "suspect": sum(1 for b in boxes if b.presence() == "suspect"),
            "gone": sum(1 for b in boxes if b.presence() == "gone"),
            "total_vcpus": sum(b.target_vcpus for b in boxes),
            "details": [b.to_dict() for b in boxes],
        }


# ── vault credential pattern (connector:<id> style, namespaced box:) ─────

def box_credential_service(box_id: str) -> str:
    """Vault service name for a box's credential: ``box:<box_id>``.
    Only this *reference* is stored on the Box; the secret itself
    lives in the encrypted vault (``accounts/vault.py``)."""
    return f"box:{box_id}"


def store_box_credential(vault: Any, box_id: str, username: str,
                         secret: str, *, credential_type: str = "password",
                         metadata: dict[str, Any] | None = None) -> Any:
    """Store a box credential in the vault.  ``vault`` is a
    :class:`~nomorals.accounts.vault.CredentialVault` passed explicitly
    by the caller (the AWS-connector pattern); the secret is never
    written to the box table, the mesh, or any JSON store."""
    meta = {"box_id": box_id, **(metadata or {})}
    return vault.store(box_credential_service(box_id), username, secret,
                       credential_type=credential_type, metadata=meta)


def load_box_credential(vault: Any, box_id: str, username: str) -> Any:
    """Load a box credential from the vault (raises when missing —
    callers decide whether that means 'prompt the operator')."""
    return vault.get(box_credential_service(box_id), username)


# ── serializable task envelopes ───────────────────────────────────────────

def probe_picklable(obj: Any) -> tuple[bool, str]:
    """Up-front picklability probe (the ``HybridExecutor`` pattern).
    Returns ``(ok, reason)``; never raises."""
    try:
        pickle.dumps(obj)
        return True, ""
    except Exception as exc:  # noqa: BLE001
        return False, f"{type(exc).__name__}: {exc}"


def probe_serializable(obj: Any) -> tuple[bool, str]:
    """Up-front JSON-serializability probe for anything crossing a
    process/network boundary.  Returns ``(ok, reason)``.  Strict:
    no ``default=str`` fallback — a value that only survives via
    ``str()`` would arrive on the far side as a different type, so it
    is refused here instead of silently mangled in transit."""
    try:
        json.dumps(obj)
        return True, ""
    except Exception as exc:  # noqa: BLE001
        return False, f"{type(exc).__name__}: {exc}"


@dataclass
class TaskEnvelope:
    """The only thing that crosses a process or network boundary.

    ``handler`` names a module-level function registered in the
    envelope handler registry (looked up by name on the far side);
    ``payload`` is plain JSON.  A live callable, a brain object, a DB
    handle, or any unpicklable state is refused at construction by
    :meth:`validate` — it fails here, loudly, instead of mid-flight
    on a far box.
    """
    task_id: str = field(default_factory=new_id)
    task_type: str = "task"
    handler: str = "ping"
    payload: dict[str, Any] = field(default_factory=dict)
    origin: str = "local"
    chat_key: str = ""
    priority: int = 0
    timeout_s: float = 0.0
    max_attempts: int = 3
    dedupe_key: str = ""
    created_at: float = field(default_factory=time.time)

    def validate(self) -> None:
        if not self.handler or "." in self.handler or " " in self.handler:
            raise ValueError(
                f"envelope handler must be a plain registered name, got {self.handler!r}")
        ok, reason = probe_serializable(self.payload)
        if not ok:
            raise ValueError(f"envelope payload is not JSON-serializable: {reason}")

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id, "task_type": self.task_type,
            "handler": self.handler, "payload": dict(self.payload),
            "origin": self.origin, "chat_key": self.chat_key,
            "priority": self.priority, "timeout_s": self.timeout_s,
            "max_attempts": self.max_attempts,
            "dedupe_key": self.dedupe_key, "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TaskEnvelope":
        return cls(
            task_id=str(data.get("task_id") or new_id()),
            task_type=str(data.get("task_type") or "task"),
            handler=str(data.get("handler") or "ping"),
            payload=dict(data.get("payload") or {}),
            origin=str(data.get("origin") or "local"),
            chat_key=str(data.get("chat_key") or ""),
            priority=int(data.get("priority") or 0),
            timeout_s=float(data.get("timeout_s") or 0.0),
            max_attempts=int(data.get("max_attempts") or 3),
            dedupe_key=str(data.get("dedupe_key") or ""),
            created_at=float(data.get("created_at") or time.time()),
        )

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), default=str)

    @classmethod
    def from_json(cls, raw: str) -> "TaskEnvelope":
        return cls.from_dict(json.loads(raw))


# ── envelope handler registry ─────────────────────────────────────────────

_HANDLERS: dict[str, Callable[..., Any]] = {}


def register_envelope_handler(name: str, fn: Callable[..., Any]) -> None:
    """Register a module-level handler callable by name from an
    envelope.  Handlers receive ``(payload, envelope)`` and return a
    JSON-serializable result.  They run in a worker process or on a
    far box: no shared brain, no main-DB handle — a handler that
    needs storage opens its own connection."""
    if not name or "." in name or " " in name:
        raise ValueError(f"handler name must be a plain name, got {name!r}")
    _HANDLERS[name] = fn


def _handler_ping(payload: dict[str, Any], envelope: TaskEnvelope) -> dict[str, Any]:
    return {"pong": True, "echo": dict(payload)}


def _handler_echo(payload: dict[str, Any], envelope: TaskEnvelope) -> dict[str, Any]:
    return dict(payload)


def _handler_add(payload: dict[str, Any], envelope: TaskEnvelope) -> dict[str, Any]:
    values = payload.get("values") or []
    if not isinstance(values, list) or not all(
            isinstance(v, (int, float)) for v in values):
        raise ValueError("add handler needs payload.values as a list of numbers")
    return {"sum": sum(values)}


def _handler_sleep(payload: dict[str, Any], envelope: TaskEnvelope) -> dict[str, Any]:
    seconds = float(payload.get("seconds") or 0.0)
    time.sleep(min(seconds, 3600.0))
    return {"slept": seconds}


def _handler_call(payload: dict[str, Any], envelope: TaskEnvelope) -> dict[str, Any]:
    """Generic shipped-call handler: ``payload`` is
    ``{"fn": <registered callable name>, "args": [...], "kwargs": {...}}``.
    The callable runs with plain ``(*args, **kwargs)`` and must return
    JSON-serializable data.  This is what :meth:`HubEnvelopeRunner.run_callable`
    ships — envelope *handlers* take ``(payload, envelope)`` and are a
    different shape, so they are not shipped directly."""
    name = str(payload.get("fn") or "")
    fn = _CALLABLE_HANDLERS.get(name)
    if fn is None:
        raise ValueError(f"unknown shipped callable: {name!r}")
    return fn(*list(payload.get("args") or []),
              **dict(payload.get("kwargs") or {}))


register_envelope_handler("ping", _handler_ping)
register_envelope_handler("echo", _handler_echo)
register_envelope_handler("add", _handler_add)
register_envelope_handler("sleep", _handler_sleep)
register_envelope_handler("call", _handler_call)

#: Plain ``(*args, **kwargs)`` callables that may be shipped to a remote
#: box via :meth:`HubEnvelopeRunner.run_callable` (the ``RemoteFarm``
#: runner shape).  Kept separate from envelope handlers on purpose:
#: a handler takes ``(payload, envelope)``; a shipped callable takes
#: its own arguments.  Only registered, module-level callables ship —
#: a closure or lambda is refused, never silently run locally.
_CALLABLE_HANDLERS: dict[str, Callable[..., Any]] = {}


def register_callable(name: str, fn: Callable[..., Any]) -> None:
    """Register a plain callable shippable to a remote box by name."""
    if not name or "." in name or " " in name:
        raise ValueError(f"callable name must be a plain name, got {name!r}")
    if "." in getattr(fn, "__qualname__", name):
        raise ValueError("only module-level callables can be shipped, "
                         f"got {getattr(fn, '__qualname__', fn)!r}")
    _CALLABLE_HANDLERS[name] = fn


def _callable_add_numbers(*values: float) -> dict[str, Any]:
    return {"sum": sum(values)}


def _callable_echo_call(*args: Any, **kwargs: Any) -> dict[str, Any]:
    return {"args": list(args), "kwargs": dict(kwargs)}


register_callable("add_numbers", _callable_add_numbers)
register_callable("echo_call", _callable_echo_call)


def execute_envelope(envelope: TaskEnvelope, *,
                     handlers: dict[str, Callable[..., Any]] | None = None
                     ) -> dict[str, Any]:
    """Run one envelope through its handler.  Returns a result dict —
    ``{"ok": True, "result": ..., "handler": ..., "duration_s": ...}``
    or ``{"ok": False, "error": ..., ...}`` — so a far-side failure is
    data, never a lost task.  Raises ``ValueError`` for an unknown
    handler name (a deployment mismatch the operator must fix)."""
    started = time.perf_counter()
    table = handlers if handlers is not None else _HANDLERS
    fn = table.get(envelope.handler)
    if fn is None:
        raise ValueError(f"unknown envelope handler: {envelope.handler!r}")
    try:
        result = fn(dict(envelope.payload), envelope)
        ok, reason = probe_serializable(result)
        if not ok:
            raise ValueError(f"handler result is not JSON-serializable: {reason}")
        return {"ok": True, "result": result, "handler": envelope.handler,
                "task_id": envelope.task_id,
                "duration_s": round(time.perf_counter() - started, 3)}
    except Exception as exc:  # noqa: BLE001 - reported on the result dict
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}",
                "handler": envelope.handler, "task_id": envelope.task_id,
                "duration_s": round(time.perf_counter() - started, 3)}


# ── local process workers ─────────────────────────────────────────────────

def _process_worker_main(task_q: Any, result_q: Any, worker_id: str) -> None:
    """Worker-process entry point (module level so ``spawn`` can import
    it on Windows and Linux).  Pulls envelopes, executes them, reports
    results + heartbeats.  A worker never touches the parent's brain,
    DB, or queues — only its handler registry."""
    last_beat = 0.0
    while True:
        now = time.monotonic()
        if now - last_beat >= 2.0:
            try:
                result_q.put(("heartbeat", worker_id, time.time()))
            except Exception:  # noqa: BLE001 - heartbeat is best effort
                pass
            last_beat = now
        try:
            msg = task_q.get(timeout=0.2)
        except _queue.Empty:
            continue
        except Exception:  # noqa: BLE001 - queue gone means shutdown
            return
        if msg is None or (isinstance(msg, tuple) and msg and msg[0] == "stop"):
            return
        try:
            envelope = TaskEnvelope.from_dict(msg)
        except Exception as exc:  # noqa: BLE001
            try:
                result_q.put(("result", "", {"ok": False,
                             "error": f"bad envelope: {exc}"}))
            except Exception:  # noqa: BLE001
                pass
            continue
        try:
            result_q.put(("started", envelope.task_id, worker_id, time.time()))
        except Exception:  # noqa: BLE001
            pass
        try:
            outcome = execute_envelope(envelope)
        except Exception as exc:  # noqa: BLE001 - unknown handler etc.
            outcome = {"ok": False,
                       "error": f"{type(exc).__name__}: {exc}",
                       "handler": envelope.handler,
                       "task_id": envelope.task_id, "duration_s": 0.0}
        try:
            result_q.put(("result", envelope.task_id, outcome))
        except Exception:  # noqa: BLE001
            return


@dataclass
class _Inflight:
    envelope: TaskEnvelope
    future: Future
    worker_id: str
    started_at: float
    attempts: int = 1


class LocalProcessPool:
    """Worker *processes* on a local box.

    ``multiprocessing`` with the ``spawn`` context (safe on Windows +
    Linux; ``fork`` is unreliable on Termux — the platform layer
    declares ``process_pool=False`` there, and this pool refuses to
    start on such a platform unless the caller explicitly overrides
    with ``allow_no_process_pool=True``).  Real parallelism past the
    GIL for CPU work; threads would not give that.

    Lifecycle: a watchdog thread sweeps on ``NM_VCPU_SPAWN_WATCHDOG_INTERVAL_S``
    (default 10 s).  A dead process is replaced and its in-flight
    envelope re-queued; a task running past ``NM_VCPU_SPAWN_STALL_S``
    (default 600 s, 0 = off) has its process *terminated* — processes,
    unlike threads, can actually be killed — and its envelope
    re-queued (attempts capped by the envelope's ``max_attempts``).
    Nothing is silently dropped: an envelope that exhausts its
    attempts fails its Future with the recorded error.
    """

    def __init__(self, *, workers: int = 0, box_id: str = "local",
                 allow_no_process_pool: bool = False,
                 stall_s: float | None = None,
                 watchdog_interval_s: float | None = None) -> None:
        self.box_id = box_id
        self._allow_no_process_pool = allow_no_process_pool
        self._stall_s = stall_s
        self._watchdog_interval_s = watchdog_interval_s
        self._ctx = _mp.get_context("spawn")
        self._task_q: Any = self._ctx.Queue()
        self._result_q: Any = self._ctx.Queue()
        self._lock = threading.RLock()
        self._workers: dict[str, Any] = {}          # worker_id -> Process
        self._heartbeats: dict[str, float] = {}
        self._inflight: dict[str, _Inflight] = {}
        self._queued: list[TaskEnvelope] = []
        self._futures: dict[str, Future] = {}
        self._next_index = 0
        self._stop = False
        self._reader_thread: threading.Thread | None = None
        self._watchdog_thread: threading.Thread | None = None
        self.stats = {"submitted": 0, "completed": 0, "failed": 0,
                      "requeued": 0, "workers_replaced": 0,
                      "workers_killed_stalled": 0, "spawned": 0}
        n = int(workers or 0)
        if n:
            self.scale_to(n)

    # ── platform gate ───────────────────────────────────────────────
    def _check_platform(self) -> None:
        if self._allow_no_process_pool:
            return
        try:
            from ..core.platform import detect_platform
            if not detect_platform().supports("process_pool"):
                raise RuntimeError(
                    "this platform declares process_pool=False (e.g. Termux: "
                    "fork is unreliable); spawned processes are refused — "
                    "use the in-process thread farm instead, or pass "
                    "allow_no_process_pool=True to override explicitly")
        except RuntimeError:
            raise
        except Exception:  # noqa: BLE001 - platform probe is best effort
            pass

    # ── lifecycle ───────────────────────────────────────────────────
    def _ensure_threads(self) -> None:
        if self._reader_thread is None or not self._reader_thread.is_alive():
            self._reader_thread = threading.Thread(
                target=self._reader_loop, name="nm-spawn-results", daemon=True)
            self._reader_thread.start()
        if self._watchdog_thread is None or not self._watchdog_thread.is_alive():
            self._watchdog_thread = threading.Thread(
                target=self._watchdog_loop, name="nm-spawn-watchdog", daemon=True)
            self._watchdog_thread.start()

    def _spawn_one(self) -> str:
        self._check_platform()
        cap = max_workers_limit()
        with self._lock:
            if cap and len(self._workers) >= cap:
                raise RuntimeError(
                    f"spawned-worker cap reached ({cap}); set "
                    "NM_VCPU_SPAWN_MAX_WORKERS=0 for unlimited")
            wid = f"{self.box_id}-proc-{self._next_index}"
            self._next_index += 1
        proc = self._ctx.Process(target=_process_worker_main,
                                 args=(self._task_q, self._result_q, wid),
                                 name=wid, daemon=True)
        proc.start()
        with self._lock:
            self._workers[wid] = proc
            self._heartbeats[wid] = time.time()
            self.stats["spawned"] += 1
        self._ensure_threads()
        _heartbeat(True)
        return wid

    def scale_to(self, n: int) -> int:
        """Resize the process pool.  ``0 = unlimited`` does not apply to
        the *target* — it applies to the cap knob; here ``n`` is the
        requested size and the cap knob still bounds it."""
        n = max(0, int(n))
        with self._lock:
            current = len(self._workers)
        if n > current:
            for _ in range(n - current):
                self._spawn_one()
        elif n < current:
            with self._lock:
                busy = {i.worker_id for i in self._inflight.values()}
                victims = sorted(self._workers,
                                 key=lambda w: (w in busy, w))[:current - n]
            for wid in victims:
                self._retire(wid)
        return len(self._workers)

    def scale_up(self, n: int = 1) -> int:
        return self.scale_to(len(self._workers) + max(1, int(n)))

    def scale_down(self, n: int = 1) -> int:
        return self.scale_to(max(0, len(self._workers) - max(1, int(n))))

    def _retire(self, worker_id: str) -> None:
        with self._lock:
            proc = self._workers.pop(worker_id, None)
            self._heartbeats.pop(worker_id, None)
            affected = [i for i in self._inflight.values()
                        if i.worker_id == worker_id]
        # A retired worker's in-flight envelope is re-queued, never
        # stranded (the watchdog only watches registered workers).
        for inflight in affected:
            self._requeue(inflight, "worker retired")
        if proc is not None:
            try:
                proc.terminate()
            except Exception:  # noqa: BLE001
                pass
            if proc is not threading.current_thread():
                proc.join(timeout=3.0)

    def worker_count(self) -> int:
        with self._lock:
            return len(self._workers)

    def queue_depth(self) -> int:
        with self._lock:
            return len(self._queued) + len(self._inflight)

    # ── submission ──────────────────────────────────────────────────
    def submit_envelope(self, envelope: TaskEnvelope) -> Future:
        """Queue an envelope for a worker process.  Returns a Future
        of the result dict.  Backpressure: when
        ``NM_VCPU_SPAWN_QUEUE_MAX`` (0 = unlimited) is hit, raises
        ``RuntimeError`` instead of growing the queue without bound."""
        envelope.validate()
        cap = queue_max_limit()
        future: Future = Future()
        with self._lock:
            if cap and (len(self._queued) + len(self._inflight)) >= cap:
                raise RuntimeError(
                    f"spawn queue full ({cap}); set NM_VCPU_SPAWN_QUEUE_MAX=0 "
                    "for unlimited")
            self._queued.append(envelope)
            self._futures[envelope.task_id] = future
            self.stats["submitted"] += 1
        if not self._workers:
            self._spawn_one()
        self._dispatch_queued()
        return future

    def _dispatch_queued(self) -> None:
        """Hand queued envelopes to worker processes, priority-first.

        Only as many envelopes as there are workers are pushed into
        the multiprocessing queue; the rest stay in the parent where
        ordering is still ours to choose.  (Pushing everything into
        the mp FIFO made envelope priority — owner work included —
        meaningless: order was frozen at submit time.)  Effective
        priority ages with wait so background envelopes cannot
        starve behind a steady owner stream; aged background work
        is capped below the owner band.
        """
        while True:
            with self._lock:
                if not self._queued or self._stop:
                    return
                capacity = max(1, len(self._workers)) - len(self._inflight)
                if capacity <= 0:
                    return
                now = time.time()
                def eff(env: TaskEnvelope) -> float:
                    aged = env.priority + max(
                        0.0, now - env.created_at) / 5.0
                    return aged if env.priority >= 10 else min(9.0, aged)
                self._queued.sort(key=lambda e: (-eff(e), e.created_at))
                envelope = self._queued.pop(0)
                future = self._futures.get(envelope.task_id)
                if future is None or envelope.task_id in self._inflight:
                    continue
                if future.cancelled():
                    self._futures.pop(envelope.task_id, None)
                    continue
                self._inflight[envelope.task_id] = _Inflight(
                    envelope=envelope, future=future, worker_id="",
                    started_at=time.time())
            try:
                self._task_q.put(envelope.to_dict(), timeout=5.0)
            except Exception as exc:  # noqa: BLE001 - re-queue, never drop
                with self._lock:
                    self._inflight.pop(envelope.task_id, None)
                    self._queued.append(envelope)
                _record_failure("workspace.vcpu_spawn.dispatch", exc)
                return

    # ── result reader ───────────────────────────────────────────────
    def _reader_loop(self) -> None:
        while not self._stop:
            try:
                msg = self._result_q.get(timeout=0.5)
            except _queue.Empty:
                continue
            except Exception:  # noqa: BLE001
                return
            kind = msg[0] if isinstance(msg, tuple) and msg else ""
            if kind == "heartbeat":
                _, wid, _ts = msg
                with self._lock:
                    if wid in self._workers:
                        self._heartbeats[wid] = time.time()
            elif kind == "started":
                _, task_id, wid, _ts = msg
                with self._lock:
                    inflight = self._inflight.get(task_id)
                    if inflight is not None:
                        inflight.worker_id = wid
                        inflight.started_at = time.time()
            elif kind == "result":
                _, task_id, outcome = msg
                self._complete(task_id, outcome)

    def _complete(self, task_id: str, outcome: dict[str, Any]) -> None:
        with self._lock:
            inflight = self._inflight.get(task_id)
            if inflight is None:
                # Stale result for an attempt the watchdog already
                # re-queued: the re-queued attempt owns the future now.
                # Drop the stale result, keep the future pending.
                return
            del self._inflight[task_id]
            future = self._futures.pop(task_id, None)
        try:
            metrics = spawn_metrics()
            metrics.incr("vcpu_spawn_tasks_total", 1,
                         route="process", outcome="ok" if outcome.get("ok") else "error")
            metrics.observe("vcpu_spawn_task_seconds",
                            float(outcome.get("duration_s") or 0.0))
        except Exception:  # noqa: BLE001
            pass
        with self._lock:
            if outcome.get("ok"):
                self.stats["completed"] += 1
            else:
                self.stats["failed"] += 1
        if future is not None and not future.done():
            try:
                future.set_result(outcome)
            except Exception:  # noqa: BLE001 - cancelled concurrently
                pass
        self._dispatch_queued()  # a worker freed: next envelope goes

    # ── watchdog (pump-watchdog pattern, for processes) ─────────────
    def _watchdog_loop(self) -> None:
        while not self._stop:
            try:
                self._watchdog_once()
            except Exception:  # noqa: BLE001 - a failed sweep never kills the watch
                _log.debug("spawn watchdog sweep failed", exc_info=True)
            interval = self._watchdog_interval_s
            if interval is None:
                interval = watchdog_interval_seconds()
            deadline = time.monotonic() + max(1.0, float(interval))
            while not self._stop and time.monotonic() < deadline:
                time.sleep(0.2)

    def _watchdog_once(self) -> None:
        stall = self._stall_s if self._stall_s is not None else stall_seconds()
        now = time.time()
        dead: list[str] = []
        stalled: list[_Inflight] = []
        with self._lock:
            for wid, proc in list(self._workers.items()):
                if not proc.is_alive():
                    dead.append(wid)
            if stall:
                for inflight in list(self._inflight.values()):
                    if now - inflight.started_at > stall:
                        stalled.append(inflight)
        for wid in dead:
            self._replace_worker(wid, reason="died")
        for inflight in stalled:
            self._kill_stalled(inflight)

    def _replace_worker(self, worker_id: str, *, reason: str) -> None:
        with self._lock:
            proc = self._workers.pop(worker_id, None)
            self._heartbeats.pop(worker_id, None)
            affected = [i for i in self._inflight.values()
                        if i.worker_id == worker_id]
        if proc is not None:
            try:
                proc.join(timeout=1.0)
            except Exception:  # noqa: BLE001
                pass
        exc = RuntimeError(f"spawn worker {worker_id} {reason} "
                           f"(exitcode={getattr(proc, 'exitcode', '?')})")
        _record_failure(f"workspace.vcpu_spawn.{worker_id}", exc)
        _record_error(exc, {"worker": worker_id, "box": self.box_id,
                            "reason": reason})
        _heartbeat(False)
        with self._lock:
            self.stats["workers_replaced"] += 1
        try:
            self._spawn_one()
        except Exception as spawn_exc:  # noqa: BLE001
            _record_failure("workspace.vcpu_spawn.spawn", spawn_exc)
        for inflight in affected:
            self._requeue(inflight, reason)

    def _kill_stalled(self, inflight: _Inflight) -> None:
        wid = inflight.worker_id
        with self._lock:
            proc = self._workers.get(wid)
            still = inflight.envelope.task_id in self._inflight
        if not still or proc is None:
            return
        detail = (f"task {inflight.envelope.task_id} ({inflight.envelope.handler}) "
                  f"on {wid} stalled past {stall_seconds():.0f}s — "
                  "terminating the process (threads cannot be killed; "
                  "processes can) and re-queueing")
        exc = TimeoutError(detail)
        _record_failure(f"workspace.vcpu_spawn.{wid}", exc)
        _record_error(exc, {"worker": wid, "box": self.box_id,
                            "task_id": inflight.envelope.task_id,
                            "handler": inflight.envelope.handler})
        _heartbeat(False)
        try:
            proc.terminate()
            proc.join(timeout=3.0)
        except Exception:  # noqa: BLE001
            pass
        with self._lock:
            self._workers.pop(wid, None)
            self._heartbeats.pop(wid, None)
            self.stats["workers_killed_stalled"] += 1
            self.stats["workers_replaced"] += 1
        try:
            self._spawn_one()
        except Exception as spawn_exc:  # noqa: BLE001
            _record_failure("workspace.vcpu_spawn.spawn", spawn_exc)
        self._requeue(inflight, "stalled")

    def _requeue(self, inflight: _Inflight, reason: str) -> None:
        envelope = inflight.envelope
        with self._lock:
            current = self._inflight.get(envelope.task_id)
            if current is not inflight:
                return
            del self._inflight[envelope.task_id]
            self.stats["requeued"] += 1
        if inflight.attempts >= max(1, envelope.max_attempts):
            future = self._futures.pop(envelope.task_id, None)
            if future is not None and not future.done():
                future.set_result({
                    "ok": False,
                    "error": f"RuntimeError: task {reason} and exhausted "
                             f"{envelope.max_attempts} attempt(s)",
                    "handler": envelope.handler, "task_id": envelope.task_id,
                    "duration_s": 0.0})
            with self._lock:
                self.stats["failed"] += 1
            return
        envelope2 = TaskEnvelope.from_dict(envelope.to_dict())
        with self._lock:
            self._futures[envelope.task_id] = inflight.future
        try:
            self._task_q.put(envelope2.to_dict(), timeout=5.0)
            with self._lock:
                self._inflight[envelope.task_id] = _Inflight(
                    envelope=envelope2, future=inflight.future,
                    worker_id="", started_at=time.time(),
                    attempts=inflight.attempts + 1)
        except Exception as exc:  # noqa: BLE001 - park it, never drop it
            with self._lock:
                self._queued.append(envelope2)
            _record_failure("workspace.vcpu_spawn.requeue", exc)
            self._dispatch_queued()

    # ── reporting / shutdown ────────────────────────────────────────
    def status(self) -> dict[str, Any]:
        with self._lock:
            workers = {wid: {"alive": bool(p.is_alive()),
                             "exitcode": p.exitcode,
                             "last_heartbeat": self._heartbeats.get(wid, 0.0)}
                       for wid, p in self._workers.items()}
            return {
                "box_id": self.box_id, "workers": len(workers),
                "queued": len(self._queued), "inflight": len(self._inflight),
                "worker_detail": workers, "stats": dict(self.stats),
            }

    def shutdown(self, *, wait: bool = True) -> None:
        self._stop = True
        with self._lock:
            workers = list(self._workers.values())
            self._workers.clear()
            queued = self._queued
            self._queued = []
        # queued-but-unstarted envelopes fail honestly, never vanish.
        with self._lock:
            inflight = list(self._inflight.values())
            self._inflight.clear()
        queued = queued + [i.envelope for i in inflight]
        for envelope in queued:
            future = self._futures.pop(envelope.task_id, None)
            if future is not None and not future.done():
                future.set_result({"ok": False,
                                   "error": "RuntimeError: pool shut down "
                                            "before the task started",
                                   "handler": envelope.handler,
                                   "task_id": envelope.task_id,
                                   "duration_s": 0.0})
        for _ in range(max(0, len(workers))):
            try:
                self._task_q.put(None, timeout=1.0)
            except Exception:  # noqa: BLE001
                break
        for proc in workers:
            try:
                proc.join(timeout=3.0 if wait else 0.1)
            except Exception:  # noqa: BLE001
                pass
            if proc.is_alive():
                try:
                    proc.terminate()
                except Exception:  # noqa: BLE001
                    pass
        for thread in (self._reader_thread, self._watchdog_thread):
            if thread is not None and thread is not threading.current_thread():
                thread.join(timeout=2.0)


# ── hub-HTTP transport runner (fills RemoteFarm runner=) ──────────────────

class HubEnvelopeRunner:
    """Run envelopes on a remote box over the mesh hub.

    Dispatches :data:`SPAWN_TASK_TYPE` via :class:`~nomorals.mesh.tasks.MeshTasks`
    (durable leased JSON queue) addressed to the far node's topic, then
    blocks on ``wait_for_result``.  The far side runs
    :func:`poll_and_execute`.  Bearer-token HTTP + retries + circuit
    breaker come from the mesh ``HttpTransport`` when the caller passes
    a hub-backed tasks object — :class:`~nomorals.mesh.tasks.TransportTasks`
    over an ``HttpTransport``; a local-DB ``MeshTasks`` works the same
    way for same-host tests (shared DB = ``LocalTransport`` semantics).
    """

    def __init__(self, mesh_tasks: Any, *, origin_node: str,
                 timeout_s: float = 120.0) -> None:
        if not origin_node:
            raise ValueError("origin_node is required")
        self.mesh_tasks = mesh_tasks
        self.origin_node = origin_node
        self.timeout_s = float(timeout_s)

    def run_envelope(self, envelope: TaskEnvelope, *,
                     target_node: str | None = None,
                     timeout_s: float | None = None) -> dict[str, Any]:
        """Dispatch + wait.  Returns the far side's result dict
        (``{"ok": ...}``).  Raises ``TimeoutError`` / ``MeshError`` when
        the far side never answers — the caller (RemoteFarm fallback)
        decides whether to re-run locally."""
        envelope.validate()
        job_id = self.mesh_tasks.dispatch(
            SPAWN_TASK_TYPE, payload=envelope.to_dict(),
            origin_node=self.origin_node, target_node=target_node,
            priority=envelope.priority,
            dedupe_key=envelope.dedupe_key or None,
            max_attempts=max(1, envelope.max_attempts))
        raw = self.mesh_tasks.wait_for_result(
            job_id, timeout=float(timeout_s or self.timeout_s))
        if isinstance(raw, str):
            try:
                raw = json.loads(raw)
            except (ValueError, TypeError):
                pass
        if isinstance(raw, dict):
            return raw
        return {"ok": True, "result": raw, "handler": envelope.handler,
                "task_id": envelope.task_id, "duration_s": 0.0}

    def run_callable(self, fn: Callable[..., Any], args: tuple,
                     kwargs: dict, *, target_node: str | None = None,
                     timeout_s: float | None = None) -> Any:
        """The ``RemoteFarm`` runner shape ``(fn, args, kwargs) -> result``.

        Honest about its limits: ``fn`` must be a *registered shipped
        callable* (see :func:`register_callable` — module-level, looked
        up by identity) and the args must be JSON-serializable.  It is
        shipped as a ``call`` envelope naming the callable; the far
        side runs it via the ``call`` envelope handler.  Anything else
        raises ``TypeError`` instead of pretending a live callable
        crossed the network — the farm's own honesty rules forbid the
        silent local fallback here, so the caller sees the refusal
        and can choose the in-process farm instead."""
        name = next((n for n, f in _CALLABLE_HANDLERS.items() if f is fn), "")
        if not name:
            raise TypeError(
                f"cannot ship callable {getattr(fn, '__qualname__', fn)!r} "
                "to a remote box: only registered shippable callables "
                f"({sorted(_CALLABLE_HANDLERS)}) cross the network; "
                "register it with register_callable, submit a "
                "TaskEnvelope, or run it on the local farm")
        ok, reason = probe_serializable({"args": list(args), "kwargs": dict(kwargs)})
        if not ok:
            raise TypeError(f"remote callable args are not JSON-serializable: {reason}")
        envelope = TaskEnvelope(
            task_type="call", handler="call",
            payload={"fn": name, "args": list(args),
                     "kwargs": dict(kwargs)},
            origin=self.origin_node)
        outcome = self.run_envelope(envelope, target_node=target_node,
                                    timeout_s=timeout_s)
        if not outcome.get("ok"):
            raise RuntimeError(outcome.get("error") or "remote task failed")
        return outcome.get("result")


def make_remote_farm_runner(mesh_tasks: Any, *, origin_node: str,
                            target_node: str | None = None,
                            timeout_s: float = 120.0) -> Callable[..., Any]:
    """Build a ``RemoteFarm.register(runner=...)`` callable from a
    :class:`HubEnvelopeRunner`.  This is the missing transport the
    census found: the seam ``runner=`` was designed but unfilled."""
    hub = HubEnvelopeRunner(mesh_tasks, origin_node=origin_node,
                            timeout_s=timeout_s)

    def _runner(fn: Callable[..., Any], args: tuple, kwargs: dict) -> Any:
        return hub.run_callable(fn, args, kwargs, target_node=target_node,
                                timeout_s=timeout_s)

    return _runner


def poll_and_execute(mesh_tasks: Any, node_id: str, *, batch: int = 5,
                     lease_seconds: float | None = None) -> int:
    """Far-side runner loop step: claim up to ``batch`` mesh tasks for
    ``node_id`` and execute the ``vcpu.spawn`` ones through their
    envelope handler, completing each with its result dict.

    Tasks of another type that were claimed by this poll are failed
    with ``retry=True`` so they return to the ready pool for their own
    consumer instead of being held by this one — re-queue, never drop.
    Returns how many spawn envelopes were executed."""
    tasks = mesh_tasks.poll(node_id, batch=batch,
                            lease_seconds=lease_seconds) if lease_seconds \
        else mesh_tasks.poll(node_id, batch=batch)
    done = 0
    for task in tasks:
        if task.task_type != SPAWN_TASK_TYPE:
            try:
                mesh_tasks.fail(task.job_id,
                                error="not a vcpu.spawn task; returned for "
                                      "its own consumer", retry=True)
            except Exception:  # noqa: BLE001
                pass
            continue
        try:
            envelope = TaskEnvelope.from_dict(task.payload or {})
            outcome = execute_envelope(envelope)
        except Exception as exc:  # noqa: BLE001
            outcome = {"ok": False,
                       "error": f"{type(exc).__name__}: {exc}",
                       "task_id": (task.payload or {}).get("task_id", ""),
                       "duration_s": 0.0}
        try:
            mesh_tasks.complete(task.job_id, result=outcome)
        except Exception:  # noqa: BLE001
            _log.debug("complete failed for %s", task.job_id, exc_info=True)
        done += 1
    return done


# ── BoxFarm: one farm over all boxes ──────────────────────────────────────

class BoxFarm:
    """Orchestrate spawned vCPUs across boxes.

    Owns the :class:`BoxRegistry`, the local :class:`LocalProcessPool`
    (per box), and the attachment of remote boxes into the
    ``Workspace``'s ``RemoteFarm`` with a hub runner.  Scaling mirrors
    the in-process autoscaler (deadband, asymmetric steps, forecast by
    queue pressure) but its actuator is *processes on a box*, not
    threads in this process.
    """

    def __init__(self, registry: BoxRegistry, *,
                 workspace: Any = None, mesh_tasks: Any = None,
                 origin_node: str = "local",
                 metrics: Any = None) -> None:
        self.registry = registry
        self.workspace = workspace
        self.mesh_tasks = mesh_tasks
        self.origin_node = origin_node
        self.metrics = metrics
        self._pools: dict[str, LocalProcessPool] = {}
        self._parked: list[TaskEnvelope] = []   # nowhere to run — held, not dropped
        self._parked_futures: dict[str, Future] = {}
        self._inflight_box: dict[str, str] = {}  # task_id -> box_id
        self._lock = threading.RLock()
        self.stats = {"spawned": 0, "shed": 0, "requeued": 0, "parked": 0,
                      "unparked": 0}

    # ── boxes ───────────────────────────────────────────────────────
    def register_box(self, *args: Any, **kwargs: Any) -> Box:
        return self.registry.register(*args, **kwargs)

    def attach_box(self, box_id: str, *, runner: Any = None) -> dict[str, Any]:
        """Attach a box to the ``Workspace`` remote farm.  A hub box
        with ``mesh_tasks`` gets a real hub runner (its mesh node is
        the target); a local box gets the default local-thread runner
        and is labelled as such in the result — the farm never claims
        a local run happened on another machine."""
        box = self.registry.get(box_id)
        if box is None:
            raise KeyError(f"unknown box: {box_id}")
        if self.workspace is None:
            raise RuntimeError("BoxFarm has no Workspace to attach to")
        use_runner = runner
        route = "local"
        if use_runner is None and box.kind in ("hub", "mesh") and self.mesh_tasks is not None:
            use_runner = make_remote_farm_runner(
                self.mesh_tasks, origin_node=self.origin_node,
                target_node=box.node_id or None)
            route = "hub"
        caps = list(box.capabilities) or ["cpu"]
        result = self.workspace.attach_remote_worker(
            box.name, host=box.host or box.node_id or "local",
            capabilities=caps, gpu=box.gpu, latency_ms=0.0,
            max_concurrent=max(1, box.target_vcpus or 2),
            runner=use_runner)
        result["route"] = route
        result["box_id"] = box.box_id
        return result

    def detach_box(self, box_id: str) -> bool:
        box = self.registry.get(box_id)
        if box is None:
            return False
        if self.workspace is not None:
            try:
                self.workspace.detach_remote_worker(box.name)
            except Exception:  # noqa: BLE001
                pass
        with self._lock:
            pool = self._pools.pop(box_id, None)
        if pool is not None:
            pool.shutdown(wait=False)
        return True

    # ── local process pools ─────────────────────────────────────────
    def local_pool(self, box_id: str = "local", *,
                   workers: int = 0) -> LocalProcessPool:
        """The process pool for a local box (created on demand)."""
        with self._lock:
            pool = self._pools.get(box_id)
            if pool is None:
                pool = LocalProcessPool(box_id=box_id)
                self._pools[box_id] = pool
            if workers:
                pool.scale_to(workers)
            return pool

    def spawn_workers(self, box_id: str, n: int) -> int:
        """Spawn ``n`` worker processes on a local box.  Remote boxes
        cannot have processes spawned from here — there is no SSH /
        cloud control plane in the repo, and this module does not
        invent one; a remote box runs its own poller
        (:func:`poll_and_execute`)."""
        box = self.registry.get(box_id)
        if box is None:
            raise KeyError(f"unknown box: {box_id}")
        if box.kind != "local":
            raise RuntimeError(
                f"cannot spawn processes on remote box {box_id} ({box.kind}): "
                "no SSH/cloud control plane exists; the box runs its own "
                "mesh poller and pulls envelopes instead")
        pool = self.local_pool(box_id)
        count = pool.scale_to(n)
        with self._lock:
            self.stats["spawned"] += n
        try:
            spawn_metrics().set_gauge("vcpu_spawn_workers",
                                      float(count), box=box_id)
        except Exception:  # noqa: BLE001
            pass
        return count

    # ── envelope submission ─────────────────────────────────────────
    def submit_envelope(self, envelope: TaskEnvelope, *,
                        box_id: str | None = None,
                        require: list[str] | None = None) -> Future:
        """Route an envelope to a box.  ``box_id`` pins it; otherwise
        the least-loaded ready box wins (local process pool first when
        it exists, else hub).  When no box is ready the envelope is
        *parked* and a Future is still returned — it resolves when a
        box appears and :meth:`drain_parked` runs, never dropped."""
        envelope.validate()
        box = self.registry.get(box_id) if box_id else None
        if box is None:
            ready = self.registry.list_ready(require)
            box = ready[0] if ready else None
        if box is None:
            future: Future = Future()
            with self._lock:
                self._parked.append(envelope)
                self._parked_futures[envelope.task_id] = future
                self.stats["parked"] += 1
            # The future stays pending; drain_parked() dispatches the
            # envelope when a box appears and forwards its result.
            return future
        with self._lock:
            self._inflight_box[envelope.task_id] = box.box_id
        if box.kind == "local":
            pool = self.local_pool(box.box_id)
            fut = pool.submit_envelope(envelope)
        elif self.mesh_tasks is not None:
            hub = HubEnvelopeRunner(self.mesh_tasks,
                                    origin_node=self.origin_node)
            fut = Future()

            def _run() -> None:
                try:
                    outcome = hub.run_envelope(
                        envelope, target_node=box.node_id or None,
                        timeout_s=envelope.timeout_s or 120.0)
                    if not fut.done():
                        fut.set_result(outcome)
                except Exception as exc:  # noqa: BLE001
                    if not fut.done():
                        fut.set_result({"ok": False,
                                        "error": f"{type(exc).__name__}: {exc}",
                                        "handler": envelope.handler,
                                        "task_id": envelope.task_id,
                                        "duration_s": 0.0})
            threading.Thread(target=_run, name="nm-spawn-hub-submit",
                             daemon=True).start()
        else:
            raise RuntimeError(
                f"box {box.box_id} is remote but no mesh_tasks transport "
                "is configured on this BoxFarm")
        fut.add_done_callback(
            lambda _f, tid=envelope.task_id: self._inflight_box.pop(tid, None))
        return fut

    def drain_parked(self) -> int:
        """Retry parked envelopes now that boxes may exist.  Returns
        how many were dispatched."""
        with self._lock:
            parked = self._parked
            self._parked = []
        moved = 0
        for envelope in parked:
            future = self._parked_futures.pop(envelope.task_id, None)
            try:
                live = self.submit_envelope(envelope)
                moved += 1
                with self._lock:
                    self.stats["unparked"] += 1
                if future is not None:
                    def _forward(src: Future, dst: Future = future) -> None:
                        try:
                            if not dst.done():
                                dst.set_result(src.result())
                        except Exception as exc:  # noqa: BLE001
                            if not dst.done():
                                dst.set_exception(exc)
                    live.add_done_callback(_forward)
            except Exception as exc:  # noqa: BLE001 - park it again, never drop
                with self._lock:
                    self._parked.append(envelope)
                    if future is not None:
                        self._parked_futures[envelope.task_id] = future
                _record_failure("workspace.vcpu_spawn.drain_parked", exc)
        return moved

    # ── autoscale (mirror of Workspace.autoscale_tick) ──────────────
    def scale_for_queue(self, box_id: str, queue_depth: int,
                        busy: float = 0.0) -> str:
        """One growth/shrink decision for a local box's process pool,
        from queue depth + busy fraction.  Deadbanded, asymmetric
        (grow fast, shrink slow), envelope-clamped; the max-workers
        knob (``NM_VCPU_SPAWN_MAX_WORKERS``, 0 = unlimited) bounds the
        top instead of the machine envelope when set.  Returns the
        action taken ('' = no change)."""
        box = self.registry.get(box_id)
        if box is None or box.kind != "local":
            return ""
        pool = self.local_pool(box_id)
        current = pool.worker_count()
        cap = max_workers_limit()
        ceiling = cap if cap else (box.max_vcpus or 0)
        if queue_depth > 0 and (not ceiling or current < ceiling):
            # hot: queue waiting while workers exist (or none yet)
            if current == 0 or queue_depth >= max(1, current):
                step = 1 if current == 0 else min(2, queue_depth)
                if ceiling:
                    step = min(step, ceiling - current)
                if step > 0:
                    pool.scale_up(step)
                    return f"scaled up +{step} → {pool.worker_count()} (queue {queue_depth})"
        if queue_depth == 0 and busy < 0.1 and current > max(1, box.min_vcpus or 1):
            pool.scale_down(1)
            return f"scaled down → {pool.worker_count()} (idle)"
        return ""

    # ── shedding ────────────────────────────────────────────────────
    def shed_box(self, box_id: str) -> dict[str, Any]:
        """A box went away: detach it, and move every in-flight
        envelope tracked for it to another ready box (re-queue), or
        park it when nowhere is ready.  Never silently drops work.
        Returns ``{"requeued": [...], "parked": [...], "box": ...}``."""
        box = self.registry.get(box_id)
        if box is None:
            raise KeyError(f"unknown box: {box_id}")
        # Collect the envelopes we still hold for this box before
        # detaching: local process-pool in-flight + queued work, with
        # the Futures their submitters hold — the re-dispatched attempt
        # must resolve the *original* Future, not a fresh one.
        held: list[tuple[TaskEnvelope, Future | None]] = []
        with self._lock:
            pool = self._pools.get(box_id)
            if pool is not None:
                with pool._lock:
                    held.extend(
                        (i.envelope, pool._futures.get(i.envelope.task_id))
                        for i in pool._inflight.values())
                    held.extend(
                        (e, pool._futures.get(e.task_id))
                        for e in pool._queued)
                    # The pool is going away with the box; clear its
                    # books so its watchdog cannot re-queue into it.
                    pool._inflight.clear()
                    pool._queued.clear()
            affected = [tid for tid, bid in self._inflight_box.items()
                        if bid == box_id]
            self.stats["shed"] += 1
        self.detach_box(box_id)
        try:
            self.registry.set_state(box_id, "off")
        except Exception:  # noqa: BLE001
            pass
        requeued: list[str] = []
        parked: list[str] = []
        for envelope, original_future in held:
            with self._lock:
                self._inflight_box.pop(envelope.task_id, None)
            try:
                new_future = self.submit_envelope(envelope)
                requeued.append(envelope.task_id)
                with self._lock:
                    self.stats["requeued"] += 1
                if original_future is not None and new_future is not original_future:
                    def _forward(src: Future, dst: Future = original_future) -> None:
                        try:
                            if not dst.done():
                                dst.set_result(src.result())
                        except Exception as exc:  # noqa: BLE001
                            if not dst.done():
                                dst.set_exception(exc)
                    new_future.add_done_callback(_forward)
            except Exception:  # noqa: BLE001 - park, never drop
                with self._lock:
                    self._parked.append(envelope)
                    if original_future is not None:
                        self._parked_futures[envelope.task_id] = original_future
                    self.stats["parked"] += 1
                parked.append(envelope.task_id)
        # Remote in-flight envelopes we no longer hold the payload for
        # (dispatched over the hub) are parked by id so the operator /
        # drain_parked can see exactly what is outstanding; the hub
        # queue itself still holds them (durable, leased) and its
        # reclaim will return them to the ready pool.
        for task_id in affected:
            if task_id not in requeued and task_id not in parked:
                parked.append(task_id)
                with self._lock:
                    self._inflight_box.pop(task_id, None)
        _log.info("box %s shed: %d re-queued, %d parked",
                  box_id, len(requeued), len(parked))
        return {"box": box_id, "requeued": requeued, "parked": parked}

    def status(self) -> dict[str, Any]:
        with self._lock:
            pools = {bid: p.status() for bid, p in self._pools.items()}
            parked = len(self._parked)
        return {
            "registry": self.registry.status(),
            "pools": pools,
            "parked": parked,
            "stats": dict(self.stats),
            "remote": (self.workspace.remote_status()
                       if self.workspace is not None else None),
        }

    def shutdown(self) -> None:
        with self._lock:
            pools = list(self._pools.values())
            self._pools.clear()
        for pool in pools:
            pool.shutdown(wait=False)


# ── ConversationRouter ────────────────────────────────────────────────────

class _AdmissionFailure(Exception):
    """Internal: the farm refused the turn before it ran (retryable)."""


class _TurnCancelled(Exception):
    """Internal: turn cancelled while queued; never executed."""


class ConversationRouter:
    """Route chat turns to farm workers with capacity.

    Invariants (from the census — the chat path's load-bearing ones):

    * **Per-sender FIFO is preserved.**  Turns for one ``(chat_key,
      sender)`` lane run strictly one at a time, in submission order
      — except the bounded overtake below.  Parallelism is *across*
      lanes: different chats, and different users in one group, run
      concurrently.  (Before the concurrency fix the lane was the
      whole chat, so one user's slow turn blocked every other user
      in that group one-for-one; the lane is the fix.)  When sender
      lanes are off (``NM_CHAT_SENDER_LANES=0``) the lane is the
      chat, i.e. the old strict per-chat FIFO.
    * **Bounded overtake.**  An owner command — or a cheap
      deterministic command (``/help``, ``/ping``, ``/list``) — jumps
      ahead of queued non-command turns in its lane.  Commands never
      jump other commands, and a command never preempts a RUNNING
      turn; the wait is at most one turn.  Off with
      ``NM_CHAT_OVERTAKE=0``.
    * **Per-chat + per-profile isolation is preserved.**  Resolution
      of the active profile is per-turn and read-only; the router
      never mutates any global chain — it only carries ``chat_key``
      (and, for envelopes, the payload) to the worker.
    * **No conversation is starved behind another's long turn.**
      A long turn blocks only its own chat's deque, never the farm:
      farm workers are picked per turn, not parked per chat (the old
      pump held a pool worker for the whole drain loop).
    * **Owner lane.**  Turns for owner chat keys submit to the farm
      with elevated priority and are counted separately; they never
      wait behind a full queue of group turns on the same farm.

    Two execution modes, chosen per turn:

    * **callable** (default): ``fn`` runs on the in-process
      ``Workspace`` thread farm — the same process, the same
      thread-safety the chat pool already relies on.  This is the
      mode a live brain turn uses today.
    * **envelope**: a :class:`TaskEnvelope` runs on a spawned worker
      (process pool or remote box).  The brain turn itself must NOT
      be sent this way — it touches shared mutable brain state and
      the single-writer DB — unless the handler is explicitly a
      serializable, side-effect-free step.  The router enforces the
      split: envelopes are validated, callables are never shipped.
    """

    def __init__(self, *, workspace: Any = None,
                 box_farm: BoxFarm | None = None,
                 metrics: Any = None,
                 owner_chat_keys: Any = None) -> None:
        self.workspace = workspace
        self.box_farm = box_farm
        self.metrics = metrics
        self.owner_chat_keys = set(owner_chat_keys or ())
        self._lock = threading.RLock()
        self._queues: dict[tuple[str, str], list] = {}  # lane -> deque
        self._active: dict[tuple[str, str], bool] = {}
        self._stats = {"submitted": 0, "completed": 0, "failed": 0,
                       "requeued": 0, "starved_avoided": 0,
                       "overtakes": 0, "farm_growths": 0}
        self._stop = False
        self._last_grow: float = 0.0
        self._lane_started: dict[tuple[str, str], tuple[str, float]] = {}

    @staticmethod
    def _lane_key(chat_key: str, sender: str) -> tuple[str, str]:
        """The serialization lane for a turn. Per (chat, sender) so
        different users in one group do not serialize behind each
        other; sender "" (unknown) collapses to the chat lane, which
        is the old strict per-chat FIFO. Off entirely when
        ``NM_CHAT_SENDER_LANES=0``."""
        if not chat_sender_lanes_enabled():
            return (chat_key, "")
        return (chat_key, str(sender or ""))

    # ── submission ──────────────────────────────────────────────────
    def submit_turn(self, chat_key: str, fn: Callable[..., Any] | None = None,
                    *args: Any, envelope: TaskEnvelope | None = None,
                    priority: int = 0, timeout: float = 0.0,
                    owner: bool = False, sender: str = "",
                    command: bool = False, cheap: bool = False,
                    kind: str = "", coalesce: bool = False,
                    **kwargs: Any) -> Future:
        """Queue one turn for ``chat_key``.  Exactly one of ``fn`` /
        ``envelope`` must be given.  Returns a Future of the turn's
        result.  Turns for one (chat, sender) lane run in order; the
        Future resolves when *this* turn runs, however many turns are
        ahead of it in its lane.  ``sender`` is the stable sender id
        ("" = unknown, lane is the whole chat).  ``command`` marks a
        slash-command turn (eligible for the bounded overtake when it
        is an owner command or ``cheap``); ``kind`` is the turn kind
        for metrics (\"command\" / \"media\" / \"text\" / \"pump\").
        ``coalesce`` opts the turn into hot-burst batching: only
        turns that carry a message as ``args[0]`` (the runtime's
        message turns) may merge — a turn with no message arg must
        never be folded into a batch, or the batch assembly would
        read a message that is not there and kill the lane's
        dispatcher."""
        if (fn is None) == (envelope is None):
            raise ValueError("submit_turn needs exactly one of fn / envelope")
        if envelope is not None:
            envelope.validate()
            envelope.chat_key = chat_key
        is_owner = bool(owner or chat_key in self.owner_chat_keys)
        future: Future = Future()
        turn = {"chat_key": chat_key, "fn": fn, "args": args,
                "kwargs": kwargs, "envelope": envelope,
                "priority": (10 if is_owner else 0) + int(priority),
                "timeout": float(timeout or 0.0),
                "future": future, "owner": is_owner,
                "sender": str(sender or ""),
                "command": bool(command), "cheap": bool(cheap),
                "kind": str(kind or (
                    "command" if command else "text")),
                "coalesce": bool(coalesce),
                "enqueued_at": time.time(), "attempts": 0,
                "_started": False, "_overtaken": 0}
        lane = self._lane_key(chat_key, sender)
        with self._lock:
            if self._stop:
                raise RuntimeError(
                    "ConversationRouter is shut down — turn refused, "
                    "not queued to a dead router")
            self._stats["submitted"] += 1
            self._queues.setdefault(lane, []).append(turn)
            active = self._active.get(lane, False)
            if not active:
                self._active[lane] = True
        if not active:
            self._kick(lane)
        try:
            metrics = self.metrics or spawn_metrics()
            metrics.set_gauge("vcpu_spawn_chat_queue_depth",
                              float(self.queue_depth(chat_key)),
                              chat="chat")
        except Exception:  # noqa: BLE001
            pass
        self._maybe_grow_farm()
        return future

    def queue_depth(self, chat_key: str | None = None) -> int:
        with self._lock:
            if chat_key is not None:
                return sum(len(q) for (c, _s), q in self._queues.items()
                           if c == chat_key)
            return sum(len(q) for q in self._queues.values())

    def _pick_next(self, turns: list) -> dict:
        """Next turn in a lane: the head of the queue — unless an owner
        command (or a cheap deterministic command) is queued behind
        non-command turns. Then the first such command jumps ahead
        (bounded overtake: commands never jump other commands, and a
        command never preempts a RUNNING turn — the wait is at most
        one turn). Off with ``NM_CHAT_OVERTAKE=0``."""
        head = turns[0]
        if not chat_overtake_enabled():
            return head
        # Bounded means bounded: after 3 overtakes the head runs
        # next no matter how many cheap commands queue behind it —
        # otherwise a command stream starves the head turn forever.
        if int(head.get("_overtaken") or 0) >= 3:
            return head
        if head.get("command") and (head.get("owner") or head.get("cheap")):
            return head
        for turn in turns[1:]:
            if not turn.get("command"):
                continue
            if turn.get("owner") or turn.get("cheap"):
                # Called with the router lock held (from _kick's loop).
                self._stats["overtakes"] += 1
                self._stats["starved_avoided"] += 1
                head["_overtaken"] = int(head.get("_overtaken") or 0) + 1
                try:
                    metrics = self.metrics or spawn_metrics()
                    metrics.incr("vcpu_spawn_turn_overtakes_total", 1)
                except Exception:  # noqa: BLE001
                    pass
                return turn
        return head

    def _maybe_grow_farm(self) -> None:
        """Grow the Workspace farm to the outstanding chat turns.

        Chat turns are I/O-bound (they wait on the LLM), so a backlog
        of concurrent chats saturates the profile-sized farm long
        before the machine is busy. The router grows the farm here
        to one worker per outstanding turn (submitted − completed −
        failed), so a backlog cannot occupy the whole farm and a
        fresh turn always finds a worker promptly. Bounded ONLY by
        ``NM_CHAT_FARM_MAX_VCPUS`` (0 = unlimited, the default).
        Growth is evaluated on every submit and after every turn
        completes (no cooldown — a burst is submitted in
        milliseconds, and a cooldown would let only the first growth
        land); it is idempotent, and the farm's own autoscaler
        reclaims idle cores afterwards — a burst leaves no permanent
        footprint. Best-effort: growth never eats a turn."""
        ws = self.workspace
        if ws is None:
            return
        # No cooldown: a burst is submitted in milliseconds, so a
        # 1s cooldown let only the first growth land and the farm
        # then sat small for the whole drain (group turns waited
        # ~4s in the queue). Growth is idempotent — ensure_capacity
        # spawns only when the target exceeds the current count, so
        # calling it on every submit grows the farm incrementally
        # (one worker per outstanding turn) and costs nothing when
        # the farm is already big enough. The farm's own autoscaler
        # reclaims idle cores afterwards.
        now = time.time()
        try:
            with self._lock:
                outstanding = (self._stats["submitted"]
                               - self._stats["completed"]
                               - self._stats["failed"])
            if outstanding <= 0:
                return
            st = ws.status()
            vcpus = int(st.get("vcpus") or 0)
            if vcpus <= 0 or outstanding <= vcpus:
                return
            cap = chat_farm_max_vcpus()
            target = outstanding if not cap else min(outstanding, cap)
            if target <= vcpus:
                return
            ws.ensure_capacity(
                target,
                reason=f"chat queue pressure ({outstanding} turns "
                f"outstanding, {vcpus} vcpus)")
            self._last_grow = now
            with self._lock:
                self._stats["farm_growths"] += 1
        except Exception:  # noqa: BLE001 - growth never eats a turn
            pass

    def _collect_batch(self, turns: list, head: dict) -> list:
        """Hot-burst coalescing: the run of consecutive non-command
        turns from the SAME sender behind ``head`` in this lane.

        Every message is still understood + recorded (that happened
        at intake, in arrival order); the batch runs ONE brain turn
        answering the discussion, quoting what it answers. Commands
        never merge (each keeps its own handling); different
        senders never merge (their lanes run in parallel instead).
        Only turns that OPTED IN (``coalesce=True`` — the runtime's
        message turns, which carry the message as ``args[0]``)
        merge: a turn with no message arg (a bare closure, a
        test turn) must never be folded into a batch. Off with
        ``NM_CHAT_COALESCE=0``. Returns the follower turns
        (excluding the head), or [] when nothing merges."""
        if not chat_coalesce_enabled():
            return []
        if not head.get("coalesce"):
            return []
        if head.get("command"):
            return []
        if head.get("kind") not in ("text", "media"):
            return []
        if not head.get("args"):
            return []
        idx = next((i for i, t in enumerate(turns) if t is head), None)
        if idx is None:
            return []
        sender = head.get("sender", "")
        followers = []
        for turn in turns[idx + 1:]:
            if turn.get("command"):
                break
            if not turn.get("coalesce"):
                break
            if turn.get("kind") not in ("text", "media"):
                break
            if not turn.get("args"):
                break
            if turn.get("sender", "") != sender:
                break
            followers.append(turn)
        return followers

    def _kick(self, lane: tuple[str, str]) -> None:
        """Start the next turn for a lane on the farm (or re-kick after
        one finishes).  Runs on a short-lived dispatcher thread so the
        submitting thread (often an adapter thread) never blocks."""
        def _run() -> None:
            while True:
                with self._lock:
                    turns = self._queues.get(lane)
                    if not turns:
                        self._active.pop(lane, None)
                        self._queues.pop(lane, None)
                        return
                    turn = self._pick_next(turns)
                    followers = self._collect_batch(turns, turn)
                    if followers:
                        # Fold the followers into the head's turn:
                        # they are answered by the batch reply, so
                        # they leave the lane queue now. On failure
                        # they are re-queued below — never silently
                        # dropped. The head's args become the batch
                        # (a list); the runtime's _process handles a
                        # list as one coalesced turn.
                        for follower in followers:
                            try:
                                turns.remove(follower)
                            except ValueError:
                                pass
                        turn["_batch_followers"] = followers
                        turn["args"] = (
                            [t["args"][0] for t in [turn, *followers]],)
                with self._lock:
                    turn["_started"] = True
                    self._lane_started[lane] = (
                        str(turn.get("kind") or ""), time.monotonic())
                try:
                    if turn["future"].cancelled():
                        # Cancelled while queued: never execute its
                        # side effects.  Followers were not answered
                        # by this turn, so they re-queue below via
                        # the failure path shape.
                        raise _TurnCancelled()
                    self._execute_turn(turn)
                except _TurnCancelled:
                    with self._lock:
                        self._stats["cancelled"] = \
                            self._stats.get("cancelled", 0) + 1
                    followers = turn.pop("_batch_followers", [])
                    if followers:
                        with self._lock:
                            queue = self._queues.setdefault(lane, [])
                            for follower in reversed(followers):
                                queue.insert(0, follower)
                except Exception as exc:  # noqa: BLE001 - turn failure is data
                    _record_failure("workspace.vcpu_spawn.router", exc)
                    _record_error(exc, {"chat_key": lane[0]})
                    if not turn["future"].done():
                        turn["future"].set_exception(exc)
                    with self._lock:
                        self._stats["failed"] += 1
                    # A failed batch must not eat its followers:
                    # they never ran, so they go back at the front
                    # of the lane in order (the idempotency scope
                    # dedupes any intake a partial batch already
                    # applied). The running dispatcher loop picks
                    # them up on its next pass. The head's own turn
                    # failed honestly (its future carries the
                    # exception).
                    followers = turn.pop("_batch_followers", [])
                    if followers:
                        with self._lock:
                            queue = self._queues.setdefault(lane, [])
                            for follower in reversed(followers):
                                queue.insert(0, follower)
                finally:
                    with self._lock:
                        self._lane_started.pop(lane, None)
                        turns = self._queues.get(lane)
                        if turns and turns and turns[0] is turn:
                            turns.pop(0)
                        elif turns:
                            try:
                                turns.remove(turn)
                            except ValueError:
                                pass
                # Growth is evaluated at submit time, but a burst is
                # submitted in milliseconds — the 1s cooldown means
                # only the first growth lands, and the farm then sits
                # small for the whole drain. Re-evaluate after every
                # turn completes, while the queue is still deep, so
                # the farm keeps scaling to the outstanding load.
                # Cooldown-gated (1s) and best-effort, never a turn.
                self._maybe_grow_farm()
        threading.Thread(target=_run, name=f"nm-spawn-router-{lane[0][:12]}",
                         daemon=True).start()

    def _execute_turn(self, turn: dict[str, Any]) -> None:
        """Run one turn on the farm and resolve its Future.

        Retry discipline (exactly-once where it matters): only a
        PRE-EXECUTION admission failure (farm queue full / no worker
        — the turn provably never ran) is retried with backoff.  A
        turn whose function ran and raised, or timed out with the
        work possibly still running detached, is NEVER re-executed:
        re-running it would duplicate its side effects (a message
        sent twice, a payment made twice).  It fails honestly once,
        recorded, and the next turn for the chat still runs.
        """
        waited = time.time() - turn["enqueued_at"]
        started = time.perf_counter()
        last_exc: Exception | None = None
        for attempt in range(4):
            turn["attempts"] = attempt + 1
            try:
                if turn["envelope"] is not None:
                    result = self._run_envelope(turn)
                else:
                    result = self._run_callable(turn)
                break
            except _AdmissionFailure as exc:
                last_exc = exc.__cause__ or exc  # type: ignore[assignment]
                if attempt < 3:
                    with self._lock:
                        self._stats["requeued"] += 1
                    time.sleep(0.5 * (attempt + 1))
                    continue
                raise last_exc  # type: ignore[misc]
        else:  # pragma: no cover - loop always breaks or raises
            raise RuntimeError("unreachable")
        elapsed = time.perf_counter() - started
        kind = str(turn.get("kind") or (
            "command" if turn.get("command") else "text"))
        try:
            metrics = self.metrics or spawn_metrics()
            metrics.observe("vcpu_spawn_turn_seconds", elapsed)
            metrics.observe(f"vcpu_spawn_turn_seconds_{kind}", elapsed)
            metrics.observe("vcpu_spawn_turn_queue_wait_seconds", waited)
            metrics.observe(
                f"vcpu_spawn_turn_queue_wait_seconds_{kind}", waited)
            metrics.incr("vcpu_spawn_turns_total", 1,
                         owner="yes" if turn["owner"] else "no",
                         mode="envelope" if turn["envelope"] is not None else "callable",
                         kind=kind)
            metrics.set_gauge("vcpu_spawn_chat_queue_depth",
                              float(self.queue_depth(turn["chat_key"])), chat="chat")
        except Exception:  # noqa: BLE001
            pass
        with self._lock:
            self._stats["completed"] += 1
        if not turn["future"].done():
            turn["future"].set_result(result)
        # A coalesced batch answers its followers too: their futures
        # resolve with the batch result. A follower left pending would
        # hang its submitter forever — the batch ate its turn, so the
        # batch's result is its answer. (On failure _kick re-queues
        # the followers instead, and their futures stay pending until
        # they run for real.)
        followers = turn.pop("_batch_followers", [])
        for follower in followers:
            fut = follower.get("future")
            if fut is not None and not fut.done():
                fut.set_result(result)
        with self._lock:
            # The followers completed as part of this batch turn.
            self._stats["completed"] += len(followers)

    def _run_callable(self, turn: dict[str, Any]) -> Any:
        fn = turn["fn"]
        if self.workspace is not None:
            try:
                _name, fut = self.workspace.submit(
                    fn, *turn["args"], affinity="balanced",
                    priority=turn["priority"],
                    name=f"chat:{turn['chat_key'][:16]}",
                    timeout=turn["timeout"])
            except Exception as exc:  # noqa: BLE001 - never ran: retryable
                raise _AdmissionFailure(str(exc)) from exc
            # From here the turn may run: its result/exception/timeout
            # is final, never retried (see _execute_turn).
            return fut.result(timeout=(turn["timeout"] or None) or None)
        # No farm: run inline on the router thread (tests / degraded mode).
        return fn(*turn["args"], **turn["kwargs"])

    def _run_envelope(self, turn: dict[str, Any]) -> Any:
        if self.box_farm is None:
            raise RuntimeError("no BoxFarm configured for envelope turns")
        try:
            fut = self.box_farm.submit_envelope(turn["envelope"])
        except Exception as exc:  # noqa: BLE001 - never ran: retryable
            raise _AdmissionFailure(str(exc)) from exc
        timeout = turn["timeout"] or None
        return fut.result(timeout=timeout)

    # ── reporting ───────────────────────────────────────────────────
    def status(self) -> dict[str, Any]:
        with self._lock:
            per_chat: dict[str, int] = {}
            per_lane: dict[str, int] = {}
            for (chat_key, sender), turns in self._queues.items():
                per_chat[chat_key] = per_chat.get(chat_key, 0) + len(turns)
                per_lane[f"{chat_key}|{sender or ''}"] = len(turns)
            now = time.monotonic()
            lanes_running = {
                f"{c}|{s or ''}": round(now - started, 1)
                for (c, s), (_kind, started) in self._lane_started.items()}
            return {
                "active_chats": len({c for (c, _s) in self._active}),
                "active_lanes": len(self._active),
                "lanes_running": lanes_running,
                "queued_turns": self.queue_depth(),
                "per_chat": per_chat,
                "per_lane": per_lane,
                "stats": dict(self._stats),
            }

    def shutdown(self) -> None:
        """Refuse new turns; fail queued-but-unstarted turns honestly;
        a turn already running is left to finish and resolve its own
        future (failing it here would lie about work in flight)."""
        self._stop = True
        with self._lock:
            for turns in self._queues.values():
                for turn in turns:
                    if turn.get("_started"):
                        continue
                    if not turn["future"].done():
                        try:
                            turn["future"].set_exception(RuntimeError(
                                "ConversationRouter shut down before "
                                "the turn ran"))
                        except Exception:  # noqa: BLE001 - cancelled race
                            pass
                    for follower in turn.get("_batch_followers", []):
                        fut = follower.get("future")
                        if fut is not None and not fut.done():
                            try:
                                fut.set_exception(RuntimeError(
                                    "ConversationRouter shut down "
                                    "before the turn ran"))
                            except Exception:  # noqa: BLE001
                                pass
            # Keep started turns tracked until their dispatcher
            # removes them; drop only unstarted queues.
            self._queues = {
                lane: [t for t in turns if t.get("_started")]
                for lane, turns in self._queues.items()}
            self._queues = {k: v for k, v in self._queues.items() if v}
