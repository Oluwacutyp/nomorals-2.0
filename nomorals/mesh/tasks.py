"""Mesh task dispatch over the durable work queue.

Wraps :class:`nomorals.storage.queue.WorkQueue`. Targeting uses topic
namespaces: ``mesh:broadcast`` for tasks any node may claim,
``mesh:node:<id>`` for one node. A node polls its own topic first, then
broadcast. No lease-and-filter, no wasted attempts.

Broadcast semantics are work-stealing, not fan-out: a broadcast task is
claimed by the *first* node that polls it (at-least-once per task, like
every queue job). To have every node run something, dispatch one targeted
task per node from :meth:`NodeRegistry.list_active`.

Beyond the queue's own primitives this layer adds the Temporal/Celery
gold: declarative :class:`RetryPolicy` (backoff + non-retryable errors),
task heartbeats with progress checkpoints and lease extension, idempotent
dispatch via dedupe keys, schedule-to-start expiry, capability-aware
routing, and Flower-lite queue introspection.
"""

from __future__ import annotations

import json
import math
import random
import time
from dataclasses import dataclass, field
from typing import Any

from ..core.events import Event, global_bus
from ..core.limits import register_cap
from ..core.logging_setup import get_logger
from ..storage.db import Database
from ..storage.queue import Job, WorkQueue
from .errors import MeshError, TaskNotFound

__all__ = [
    "MeshTask",
    "MeshTasks",
    "TransportTasks",
    "RetryPolicy",
    "BROADCAST_TOPIC",
    "MESH_MAX_PAYLOAD_BYTES", "_payload_limit",
    "format_tasks_table",
]

_log = get_logger(__name__)


# Canonical DDL for the work queue lives in migration V5
# (nomorals.storage.migrations); this mirrors it so a MeshTasks built on a
# fresh Database (CLI, tests) works without running the full migration
# suite. IF NOT EXISTS keeps it a no-op on migrated databases.
WORK_QUEUE_DDL = """
CREATE TABLE IF NOT EXISTS work_queue (
    id           TEXT PRIMARY KEY,
    topic        TEXT NOT NULL,
    payload      TEXT NOT NULL DEFAULT '{}',
    priority     INTEGER NOT NULL DEFAULT 0,
    status       TEXT NOT NULL DEFAULT 'ready',
    attempts     INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 5,
    available_at REAL NOT NULL DEFAULT 0,
    lease_until  REAL NOT NULL DEFAULT 0,
    lease_owner  TEXT NOT NULL DEFAULT '',
    result       TEXT NOT NULL DEFAULT '',
    error        TEXT NOT NULL DEFAULT '',
    created_at   REAL NOT NULL,
    updated_at   REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_work_queue_ready
    ON work_queue(topic, status, priority DESC, available_at);
CREATE INDEX IF NOT EXISTS idx_work_queue_lease
    ON work_queue(status, lease_until);
"""

#: Task heartbeats land here: the Temporal-style progress checkpoint a
#: retried attempt can read to resume instead of restarting from zero.
PROGRESS_TABLE_DDL = """
CREATE TABLE IF NOT EXISTS mesh_task_progress (
    job_id     TEXT PRIMARY KEY,
    detail     TEXT NOT NULL DEFAULT '{}',
    updated_at REAL NOT NULL DEFAULT 0
);
"""


def _emit(topic: str, data: dict[str, Any]) -> None:
    """Publish a telemetry event. Best-effort: a broken bus or subscriber
    must never break mesh task handling (fail-open telemetry, fail-closed
    function)."""
    try:
        global_bus.publish(Event(topic=topic, data=data, source=__name__))
    except Exception:  # noqa: BLE001 - telemetry is fail-open
        _log.debug("event %s failed", topic, exc_info=True)

BROADCAST_TOPIC = "mesh:broadcast"

#: Task payloads are envelopes, not file transfers — a runaway producer
#: embedding megabytes would bloat the queue DB and slow every poll.
#: Anything bigger belongs in the artifact store with a reference here.
#: Configurable: ``NM_MESH_MAX_PAYLOAD_BYTES`` (bytes, ``0`` = unlimited).
#: The default stays 1 MiB; the limit is read at dispatch time so a
#: process that changes the env var sees the new value.
# Registration only (slice 33): _payload_limit() already reads this
# knob at call time; 0 = no payload bound. Protective: the 1 MiB
# default keeps a runaway producer from bloating the queue DB.
register_cap("NM_MESH_MAX_PAYLOAD_BYTES", 1048576, area="mesh",
             what="largest mesh task payload accepted, bytes (0 = unlimited)",
             protective=True)


def _payload_limit() -> int:
    import os as _os
    raw = _os.environ.get("NM_MESH_MAX_PAYLOAD_BYTES")
    if raw is None or not str(raw).strip():
        return 1 * 1024 * 1024
    try:
        return max(0, int(str(raw).strip()))
    except ValueError:
        return 1 * 1024 * 1024


MESH_MAX_PAYLOAD_BYTES = 1 * 1024 * 1024

#: How long a task heartbeat extends the lease when the caller doesn't
#: say otherwise (Temporal's heartbeat-timeout idea, worker-side).
DEFAULT_HEARTBEAT_LEASE_SECONDS = 300.0


def _node_topic(node_id: str) -> str:
    return f"mesh:node:{node_id}"


@dataclass
class RetryPolicy:
    """Declarative retry policy (Temporal-style).

    ``non_retryable_errors`` are case-insensitive substrings matched
    against the failure message: a validation error should go straight
    to the dead-letter queue instead of burning attempts.
    """

    initial_delay: float = 1.0
    backoff: float = 2.0
    max_delay: float = 600.0
    max_attempts: int = 5
    non_retryable_errors: list[str] = field(default_factory=list)

    def next_delay(self, attempt: int) -> float:
        """Full-jitter backoff for ``attempt`` (0-based), à la AWS:
        ``uniform(0, min(max_delay, initial_delay * backoff**attempt))``.
        """
        cap = min(self.max_delay, self.initial_delay * (self.backoff ** max(0, attempt)))
        return random.uniform(0.0, max(0.0, cap))

    def is_retryable(self, error: str) -> bool:
        lowered = (error or "").lower()
        return not any(
            marker.lower() in lowered for marker in self.non_retryable_errors
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "initial_delay": self.initial_delay,
            "backoff": self.backoff,
            "max_delay": self.max_delay,
            "max_attempts": self.max_attempts,
            "non_retryable_errors": list(self.non_retryable_errors),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "RetryPolicy | None":
        """Strict: garbage refuses by name instead of silently
        becoming no policy (a bare string never char-splits)."""
        if data is None or data == {}:
            return None
        if not isinstance(data, dict):
            raise ValueError("retry_policy must be an object")
        unknown = sorted(set(data) - {"initial_delay", "backoff",
                                      "max_delay", "max_attempts",
                                      "non_retryable_errors"})
        if unknown:
            raise ValueError(
                f"unknown retry_policy field(s): {', '.join(unknown)}")
        out: dict[str, Any] = {}
        for fname, default in (("initial_delay", 1.0),
                               ("backoff", 2.0), ("max_delay", 600.0)):
            value = data.get(fname, default)
            if isinstance(value, bool) or not isinstance(
                    value, (int, float)) or not math.isfinite(value) \
                    or value < 0:
                raise ValueError(
                    f"retry_policy.{fname} must be a finite number >= 0")
            out[fname] = float(value)
        attempts = data.get("max_attempts", 5)
        if isinstance(attempts, bool) or not isinstance(attempts, int) \
                or attempts < 1:
            raise ValueError(
                "retry_policy.max_attempts must be an integer >= 1")
        markers = data.get("non_retryable_errors") or []
        if isinstance(markers, str) or not isinstance(markers, list) \
                or any(not isinstance(m, str) for m in markers):
            raise ValueError(
                "retry_policy.non_retryable_errors must be a list "
                "of strings")
        return cls(max_attempts=attempts,
                   non_retryable_errors=list(markers), **out)


@dataclass
class MeshTask:
    job_id: str
    task_type: str
    payload: dict[str, Any]
    target_node: str | None
    origin_node: str
    priority: int = 0
    attempts: int = 0
    status: str = ""
    created_at: float = 0.0
    #: F02 lease generation token from the queue lease.  Presenting
    #: it on complete/fail fences the write to this exact lease —
    #: a stale worker cannot overwrite the current owner's result.
    lease_token: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "task_type": self.task_type,
            "payload": dict(self.payload),
            "target_node": self.target_node,
            "origin_node": self.origin_node,
            "priority": self.priority,
            "attempts": self.attempts,
            "status": self.status,
            "created_at": self.created_at,
            "lease_token": self.lease_token,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "MeshTask":
        """Rebuild from :meth:`to_dict` output (hub HTTP wire format)."""
        if not isinstance(data, dict):
            raise ValueError("mesh task must be an object")
        payload = data.get("payload")
        if payload is not None and not isinstance(payload, dict):
            raise ValueError("mesh task payload must be an object")
        for fname in ("job_id", "task_type", "origin_node", "status",
                      "target_node"):
            if data.get(fname) is not None and not isinstance(
                    data.get(fname), str):
                raise ValueError(f"mesh task {fname} must be a string")
        for fname in ("priority", "attempts"):
            value = data.get(fname)
            if value is not None and (isinstance(value, bool)
                                      or not isinstance(value, int)):
                raise ValueError(f"mesh task {fname} must be an integer")
        created = data.get("created_at")
        if created is not None and (isinstance(created, bool)
                                    or not isinstance(
                                        created, (int, float))):
            raise ValueError("mesh task created_at must be a number")
        return cls(
            job_id=data.get("job_id") or "",
            task_type=data.get("task_type") or "",
            payload=dict(payload or {}),
            target_node=data.get("target_node"),
            origin_node=data.get("origin_node") or "",
            priority=data.get("priority") or 0,
            attempts=data.get("attempts") or 0,
            status=data.get("status") or "",
            created_at=float(created or 0.0),
            lease_token=str(data.get("lease_token") or ""),
        )

    def describe(self) -> str:
        """One-line human summary for CLI/status output."""
        target = f"→{self.target_node[:8]}" if self.target_node else "→broadcast"
        state = f" · {self.status}" if self.status else ""
        return (
            f"◆ {self.job_id[:8]} · {self.task_type} {target} "
            f"· pri {self.priority} · attempt {self.attempts}{state}"
        )


def format_tasks_table(tasks: list[MeshTask]) -> str:
    """God-tier task table for CLI/dashboard rendering."""
    if not tasks:
        return "no mesh tasks"
    rows = [
        (
            f"◆ {t.job_id[:8]}",
            t.task_type,
            (t.target_node[:8] if t.target_node else "broadcast"),
            t.origin_node[:8] if t.origin_node else "—",
            str(t.priority),
            str(t.attempts),
            t.status or "—",
        )
        for t in tasks
    ]
    headers = ("job", "type", "target", "origin", "pri", "tries", "status")
    widths = [
        max(len(str(row[i])) for row in [headers, *rows])
        for i in range(len(headers))
    ]
    lines = [
        "  ".join(h.ljust(widths[i]) for i, h in enumerate(headers)),
        "  ".join("─" * w for w in widths),
    ]
    lines.extend(
        "  ".join(str(cell).ljust(widths[i]) for i, cell in enumerate(row))
        for row in rows
    )
    return "\n".join(lines)


class MeshTasks:
    """Dispatch and poll for mesh tasks."""

    def __init__(
        self,
        db: Database,
        queue: WorkQueue | None = None,
        registry: Any | None = None,
        ensure_schema: bool = True,
    ) -> None:
        self.db = db
        self.queue = queue or WorkQueue(db)
        if ensure_schema:
            # WorkQueue itself doesn't create its table (migrations
            # do); a mesh built on a fresh database must still work.
            # Read-only compositions pass ensure_schema=False so a
            # read never creates tables.
            self.db.executescript(WORK_QUEUE_DDL)
            self.db.executescript(PROGRESS_TABLE_DDL)
        #: Optional NodeRegistry for capability-aware routing. Kept as Any
        #: to avoid a hard import cycle (node.py doesn't import tasks.py,
        #: but staying loose keeps the seam test-friendly).
        self.registry = registry

    # ── dispatch ─────────────────────────────────────────────────────

    def dispatch(
        self,
        task_type: str,
        payload: dict[str, Any] | None = None,
        *,
        origin_node: str,
        target_node: str | None = None,
        priority: int = 0,
        delay: float = 0.0,
        max_attempts: int = 5,
        dedupe_key: str | None = None,
        retry_policy: RetryPolicy | None = None,
        expire_after: float | None = None,
        target_capabilities: list[str] | None = None,
        target_labels: dict[str, str] | None = None,
        max_depth: int | None = None,
    ) -> str:
        """Queue a task. ``target_node=None`` leaves the task unclaimed by
        any specific node: the first node to poll takes it (work-stealing).

        ``dedupe_key`` makes dispatch idempotent (Temporal workflow-ID
        reuse idea): while a live task holds the key, re-dispatch returns
        the existing job id instead of queueing a duplicate.

        ``retry_policy`` is a :class:`RetryPolicy`: backoff shape plus
        non-retryable error markers. Its ``max_attempts`` wins over the
        ``max_attempts`` argument.

        ``expire_after`` is the schedule-to-start timeout in seconds: a
        task nobody picks up in time is reaped as expired instead of
        running stale.

        ``target_capabilities`` / ``target_labels`` route by selector
        (Kubernetes nodeSelector style) instead of naming a node: the
        freshest ready node matching the selector becomes the target.
        Needs a registry (pass one to the constructor).
        """
        if not isinstance(task_type, str) or not task_type.strip():
            raise ValueError("task_type is required")
        if not isinstance(origin_node, str) or not origin_node.strip():
            raise ValueError("origin_node is required")
        if payload is not None and not isinstance(payload, dict):
            raise ValueError("payload must be an object")
        if target_node is not None and (not isinstance(target_node, str)
                                        or not target_node.strip()):
            raise ValueError("target_node must be a non-blank string")
        if isinstance(priority, bool) or not isinstance(priority, int):
            raise ValueError("priority must be an integer")
        for fname, value in (("delay", delay),
                             ("expire_after", expire_after)):
            if value is not None and (isinstance(value, bool)
                                      or not isinstance(
                                          value, (int, float))
                                      or not math.isfinite(value)):
                raise ValueError(f"{fname} must be a finite number")
        if delay < 0:
            raise ValueError("delay must be >= 0 (0 is immediate)")
        if isinstance(max_attempts, bool) or not isinstance(
                max_attempts, int) or max_attempts < 1:
            raise ValueError(
                "max_attempts must be an integer >= 1 "
                "(0 is refused, never widened)")
        if dedupe_key is not None and (not isinstance(dedupe_key, str)
                                       or not dedupe_key.strip()):
            raise ValueError("dedupe_key must be a non-blank string")
        if target_capabilities is not None and (
                isinstance(target_capabilities, str)
                or not isinstance(target_capabilities, (list, tuple))
                or any(not isinstance(c, str) or not c.strip()
                       for c in target_capabilities)):
            raise ValueError(
                "target_capabilities must be a list of strings")
        if target_labels is not None and (
                not isinstance(target_labels, dict)
                or any(not isinstance(k, str) or not isinstance(v, str)
                       for k, v in target_labels.items())):
            raise ValueError("target_labels must map strings to strings")
        if max_depth is not None and (isinstance(max_depth, bool)
                                      or not isinstance(max_depth, int)
                                      or max_depth < 1):
            raise ValueError("max_depth must be an integer >= 1")
        if target_node and (target_capabilities or target_labels):
            raise ValueError(
                "target_node and target_capabilities/target_labels are "
                "mutually exclusive"
            )
        if dedupe_key:
            # Dedupe is global across mesh topics: the queue's
            # queueing_lock is scoped (topic, lock), so the same
            # key routed to a node and then broadcast used to
            # queue twice despite the idempotency promise.
            try:
                rows = self.db.query(
                    f"SELECT id FROM {self.queue.TABLE} "
                    "WHERE topic LIKE 'mesh:%' "
                    "AND queueing_lock = ? "
                    "AND status IN ('ready','leased') LIMIT 1",
                    (f"mesh:{dedupe_key}",))
            except Exception:  # noqa: BLE001 - pre-lock-column DB
                rows = []
            if rows:
                return str(rows[0]["id"])
        payload = payload or {}
        size = len(json.dumps(payload, default=str))
        _limit = _payload_limit()
        if _limit and size > _limit:
            from .errors import PayloadTooLarge
            raise PayloadTooLarge(
                f"task payload is {size} bytes (limit "
                f"{_limit}); put large blobs in the artifact "
                "store and reference them instead")
        if target_capabilities or target_labels:
            target_node = self._resolve_selector(
                target_capabilities, target_labels)
        if retry_policy is not None:
            max_attempts = retry_policy.max_attempts
        envelope = {
            "task_type": task_type,
            "payload": payload,
            "target_node": target_node,
            "origin_node": origin_node,
            "enqueued_at": time.time(),
            "retry_policy": retry_policy.to_dict() if retry_policy else None,
        }
        if expire_after is not None:
            if expire_after <= 0:
                raise ValueError("expire_after must be positive")
            envelope["expire_at"] = time.time() + expire_after
        topic = BROADCAST_TOPIC if target_node is None else _node_topic(target_node)
        job_id = self.queue.enqueue(
            topic,
            envelope,
            priority=priority,
            delay=delay,
            max_attempts=max_attempts,
            queueing_lock=f"mesh:{dedupe_key}" if dedupe_key else "",
            max_depth=max_depth,
        )
        _log.info(
            "mesh task %s dispatched: %s -> %s",
            job_id, origin_node, target_node or "broadcast",
        )
        _emit("mesh.task.dispatched", {
            "job_id": job_id,
            "task_type": task_type,
            "origin_node": origin_node,
            "target_node": target_node,
            "dedupe_key": dedupe_key,
        })
        return job_id

    def dispatch_many(
        self,
        task_type: str,
        payloads: list[dict[str, Any]],
        *,
        origin_node: str,
        target_node: str | None = None,
        priority: int = 0,
        **kwargs: Any,
    ) -> list[str]:
        """Fan out one task type over many payloads (batch enqueue).

        Same-topic payloads enqueue in one queue transaction
        (``enqueue_many``) instead of N serial round-trips; return
        order matches input order.  A shared ``dedupe_key`` across
        a batch would dedupe the batch into one task — refused
        loudly instead of silently dropping work.
        """
        if kwargs.get("dedupe_key"):
            raise ValueError(
                "dispatch_many with a shared dedupe_key would "
                "collapse the batch to one task; dispatch "
                "individually with per-item keys")
        if not payloads:
            return []
        # Validate + resolve routing once via the single-dispatch
        # rules by building envelopes exactly as dispatch() does.
        ids: list[str] = []
        # Group consecutive same-topic items for transactional batch.
        # (Selector routing may pick different nodes per item as
        # pending depth changes, so resolve per item, batch per run.)
        pending: list[tuple[str, dict[str, Any], dict[str, Any]]] = []
        for payload in payloads:
            # Reuse dispatch() validation by dry-checking payload size
            # and selector here, then enqueue in batches below.
            size = len(json.dumps(payload or {}, default=str))
            _limit = _payload_limit()
            if _limit and size > _limit:
                from .errors import PayloadTooLarge
                raise PayloadTooLarge(
                    f"task payload is {size} bytes (limit {_limit})")
            target = target_node
            caps = kwargs.get("target_capabilities")
            labels = kwargs.get("target_labels")
            if caps or labels:
                target = self._resolve_selector(caps, labels)
            policy = kwargs.get("retry_policy")
            envelope = {
                "task_type": task_type, "payload": payload or {},
                "target_node": target, "origin_node": origin_node,
                "enqueued_at": time.time(),
                "retry_policy": policy.to_dict() if policy else None,
            }
            if kwargs.get("expire_after") is not None:
                envelope["expire_at"] = (
                    time.time() + float(kwargs["expire_after"]))
            topic = (BROADCAST_TOPIC if target is None
                     else _node_topic(target))
            pending.append((topic, envelope, {
                "priority": priority,
                "delay": float(kwargs.get("delay") or 0.0),
                "max_attempts": int(
                    policy.max_attempts if policy
                    else kwargs.get("max_attempts", 5)),
                "max_depth": kwargs.get("max_depth"),
            }))
        # Batch runs of the same topic+options in one transaction.
        i = 0
        while i < len(pending):
            j = i
            while (j < len(pending)
                   and pending[j][0] == pending[i][0]
                   and pending[j][2] == pending[i][2]):
                j += 1
            run = pending[i:j]
            if len(run) == 1:
                ids.append(self.queue.enqueue(
                    run[0][0], run[0][1], **run[0][2]))
            else:
                ids.extend(self.queue.enqueue_many(
                    run[0][0], [e for _t, e, _o in run], **run[0][2]))
            i = j
        _emit("mesh.task.dispatched_many",
              {"count": len(ids), "task_type": task_type,
               "origin_node": origin_node})
        return ids

    def _resolve_selector(
        self,
        capabilities: list[str] | None,
        labels: dict[str, str] | None,
    ) -> str:
        if self.registry is None:
            raise ValueError(
                "target_capabilities/target_labels need a NodeRegistry "
                "(pass registry= to MeshTasks)")
        matches = self.registry.select(
            capabilities=capabilities, labels=labels)
        if not matches:
            # Truthful failure shape: matching-but-suspect nodes are
            # an access-path problem (NodeSuspect, retryable), not
            # "no such node exists".
            suspect = [
                n for n in self.registry.list_suspect()
                if n.matches(capabilities=capabilities, labels=labels)]
            if suspect:
                from .errors import NodeSuspect
                raise NodeSuspect(
                    f"{len(suspect)} node(s) match "
                    f"capabilities={capabilities or []} "
                    f"labels={labels or {}} but all are suspect "
                    f"(missed heartbeats); retry or broadcast")
            raise MeshError(
                f"no active node matches capabilities={capabilities or []} "
                f"labels={labels or {}}")
        # Least-loaded, not freshest-only: freshest-only herded
        # every selector task onto the node that heartbeated last.
        # Pending depth per node topic breaks the herd; freshness
        # (list order) breaks ties.
        def _pending(node_id: str) -> int:
            rows = self.db.query(
                f"SELECT COUNT(*) AS n FROM {self.queue.TABLE} "
                "WHERE topic=? AND status IN ('ready','leased')",
                (_node_topic(node_id),))
            return int(rows[0]["n"]) if rows else 0
        node = min(matches, key=lambda n: _pending(n.node_id))
        _log.info("mesh selector routed task to node %s (%s)",
                  node.node_id, node.name)
        return node.node_id

    # ── poll / lifecycle ─────────────────────────────────────────────

    def poll(
        self,
        node_id: str,
        *,
        batch: int = 5,
        lease_seconds: float | None = None,
    ) -> list[MeshTask]:
        """Claim up to ``batch`` tasks for ``node_id``.

        Checks the node's own topic first, then broadcast. Leases are
        atomic; tasks for other nodes are never touched.
        """
        if not isinstance(node_id, str) or not node_id.strip():
            raise ValueError("node_id is required")
        if isinstance(batch, bool) or not isinstance(batch, int) \
                or batch < 1:
            raise ValueError(
                "batch must be an integer >= 1 "
                "(0 is refused, never widened)")
        if lease_seconds is not None and (
                isinstance(lease_seconds, bool)
                or not isinstance(lease_seconds, (int, float))
                or not math.isfinite(lease_seconds)
                or lease_seconds <= 0):
            raise ValueError("lease_seconds must be positive and finite")
        tasks: list[MeshTask] = []
        worker = f"mesh:{node_id}"
        # Fairness: targeted work first, but reserve one slot for
        # broadcast when batch >= 2 — a targeted flood must not
        # starve broadcast tasks on the only node that polls.
        topics = [_node_topic(node_id), BROADCAST_TOPIC,
                  _node_topic(node_id)]
        for index, topic in enumerate(topics):
            if len(tasks) >= batch:
                break
            want = batch - len(tasks)
            if index == 0 and batch >= 2:
                want = max(1, want - 1)
            jobs = self.queue.lease(
                topic, worker=worker, lease_seconds=lease_seconds,
                batch=want,
            )
            tasks.extend(self._to_task(j) for j in jobs)
        for task in tasks:
            _emit("mesh.task.claimed", {
                "job_id": task.job_id,
                "task_type": task.task_type,
                "node_id": node_id,
            })
        return tasks

    def heartbeat(
        self,
        job_id: str,
        node_id: str,
        detail: dict[str, Any] | None = None,
        extend_seconds: float = DEFAULT_HEARTBEAT_LEASE_SECONDS,
    ) -> bool:
        """Temporal-style activity heartbeat for a running task.

        Records ``detail`` as the progress checkpoint (a retry can resume
        from it instead of restarting) and extends the job's lease so a
        long task isn't reclaimed while it's still working. Returns False
        when the lease is already lost — the worker must stop, another
        worker may have picked the task up.
        """
        if detail is not None and not isinstance(detail, dict):
            raise ValueError("task heartbeat detail must be an object")
        if isinstance(extend_seconds, bool) or not isinstance(
                extend_seconds, (int, float)) \
                or not math.isfinite(extend_seconds) \
                or extend_seconds <= 0:
            raise ValueError(
                "extend_seconds must be positive and finite "
                "(0 is refused, never widened)")
        if self.queue.get(job_id) is None:
            # No orphan progress rows for jobs that do not exist.
            return False
        self.db.execute(
            """INSERT INTO mesh_task_progress (job_id, detail, updated_at)
               VALUES (?, ?, ?)
               ON CONFLICT(job_id) DO UPDATE
               SET detail=excluded.detail, updated_at=excluded.updated_at""",
            (job_id, json.dumps(detail or {}), time.time()),
        )
        alive = self.queue.extend_lease(
            job_id, f"mesh:{node_id}", extend_seconds)
        _emit("mesh.task.progress", {
            "job_id": job_id, "node_id": node_id,
            "lease_alive": alive, "detail_keys": sorted((detail or {}).keys()),
        })
        return alive

    def progress(self, job_id: str) -> dict[str, Any]:
        """Last heartbeat checkpoint for a task ({} when never heartbeated)."""
        row = self.db.query_one(
            "SELECT detail FROM mesh_task_progress WHERE job_id=?", (job_id,))
        if not row or not row["detail"]:
            return {}
        try:
            parsed = json.loads(row["detail"])
        except (ValueError, TypeError) as exc:
            raise MeshError(
                f"mesh task {job_id} progress is corrupt "
                "(stored bytes preserved)") from exc
        if not isinstance(parsed, dict):
            raise MeshError(
                f"mesh task {job_id} progress is corrupt: not a "
                "JSON object (stored bytes preserved)")
        return parsed

    def _clear_progress(self, job_id: str) -> None:
        try:
            self.db.execute(
                "DELETE FROM mesh_task_progress WHERE job_id=?",
                (job_id,))
        except Exception:  # noqa: BLE001 - cleanup is best-effort
            _log.debug("progress cleanup failed", exc_info=True)

    def complete(self, job_id: str, result: Any = None, *,
                 lease_token: str = "") -> bool:
        """Complete a task.  With ``lease_token`` the write is
        fenced to that lease generation (stale worker → False,
        nothing mutated); without it, the administrative path."""
        landed = self.queue.complete(
            job_id, result=result, lease_token=lease_token or None)
        if landed:
            # Keep the final progress checkpoint as the job's
            # receipt (job detail after complete); dead/cancel
            # still clear it.
            _emit("mesh.task.completed", {"job_id": job_id})
        return bool(landed)

    def fail(self, job_id: str, error: str = "", *, retry: bool = True,
             lease_token: str = "") -> str:
        """Record a failure. Honors the task's :class:`RetryPolicy`:
        non-retryable errors go straight to the dead-letter queue,
        and the policy's jittered backoff — not just the queue's
        default — sets the retry delay.  Returns the queue verdict
        (``retrying`` | ``dead`` | ``stale``)."""
        if not isinstance(retry, bool):
            raise ValueError("retry must be a boolean")
        if not isinstance(error, str):
            raise ValueError("error must be a string")
        job = self.queue.get(job_id)
        if job is None:
            raise TaskNotFound(f"no task with job id {job_id}")
        policy = RetryPolicy.from_dict((job.payload or {}).get("retry_policy"))
        if policy is not None and not policy.is_retryable(error):
            retry = False
            _log.info("mesh task %s hit non-retryable error; not retrying",
                      job_id)
        verdict = self.queue.fail(job_id, error=error, retry=retry,
                                  lease_token=lease_token or None)
        if verdict == "retrying" and policy is not None:
            # The declarative policy must actually govern delay:
            # earlier it was parsed for max_attempts/non-retryable
            # only and its backoff shape was silently ignored.
            delay = policy.next_delay(max(0, int(job.attempts) - 1))
            self.db.execute(
                f"UPDATE {self.queue.TABLE} SET available_at=? "
                "WHERE id=? AND status='ready'",
                (time.time() + delay, job_id))
        if verdict == "dead":
            self._clear_progress(job_id)
        _emit("mesh.task.failed", {"job_id": job_id, "error": error,
                                   "retry": retry, "verdict": verdict})
        return str(verdict)

    def cancel(self, job_id: str) -> bool:
        """Cancel a live task. Returns False when already terminal/missing."""
        cancelled = self.queue.cancel(job_id)
        if cancelled:
            self._clear_progress(job_id)
            _emit("mesh.task.cancelled", {"job_id": job_id})
        return cancelled

    def result(self, job_id: str) -> Any:
        """Stored result of a finished task. Raises TaskNotFound when the
        job doesn't exist; returns None when unfinished."""
        if self.queue.get(job_id) is None:
            raise TaskNotFound(f"no task with job id {job_id}")
        return self.queue.result_of(job_id)

    def wait_for_result(self, job_id: str, timeout: float = 30.0) -> Any:
        """Block until the task finishes; return its result.

        Raises TaskNotFound for unknown ids, TimeoutError on timeout, and
        MeshError when the task died or was cancelled.
        """
        if isinstance(timeout, bool) or not isinstance(
                timeout, (int, float)) or not math.isfinite(timeout) \
                or timeout < 0:
            raise ValueError(
                "timeout must be a finite number >= 0 "
                "(0 checks once)")
        if self.queue.get(job_id) is None:
            raise TaskNotFound(f"no task with job id {job_id}")
        try:
            return self.queue.wait_for(job_id, timeout=timeout)
        except TimeoutError:
            raise
        except Exception as exc:  # StorageError from the queue layer
            raise MeshError(str(exc)) from exc

    def retry_dead(self, job_id: str, *, delay: float = 0.0) -> bool:
        """Replay a dead-letter task (operator fixed the cause)."""
        replayed = self.queue.retry_dead(job_id, delay=delay)
        if replayed:
            _emit("mesh.task.replayed", {"job_id": job_id})
        return replayed

    def dead(self, limit: int = 100) -> list[MeshTask]:
        """Inspect the dead-letter queue (mesh topics only)."""
        if isinstance(limit, bool) or not isinstance(limit, int) \
                or limit < 1:
            raise ValueError("limit must be an integer >= 1")
        return [
            self._to_task(j)
            for j in self.queue.dead_jobs(limit=limit)
            if (j.topic or "").startswith("mesh:")
        ]

    def reclaim(self) -> int:
        """Return expired-lease tasks to the ready pool (crashed workers)."""
        return self.queue.reclaim_expired()

    def reap_expired(self) -> int:
        """Fail tasks whose schedule-to-start deadline passed unclaimed.

        Expired tasks go to the dead-letter queue with an explanatory
        error instead of running stale. Returns the count reaped.
        """
        now = time.time()
        try:
            rows = self.db.query(
                f"""SELECT id, payload FROM {self.queue.TABLE}
                    WHERE topic LIKE 'mesh:%' AND status = 'ready'
                      AND json_extract(payload, '$.expire_at')
                          IS NOT NULL
                      AND json_extract(payload, '$.expire_at') <= ?""",
                (now,))
        except Exception:  # noqa: BLE001 - old sqlite: scan fallback
            rows = self.db.query(
                f"""SELECT id, payload FROM {self.queue.TABLE}
                    WHERE topic LIKE 'mesh:%' AND status = 'ready'"""
            )
        reaped = 0
        for row in rows:
            try:
                payload = json.loads(row["payload"] or "{}")
            except (ValueError, TypeError):
                continue
            expire_at = payload.get("expire_at")
            if expire_at and float(expire_at) <= now:
                self.queue.fail(
                    row["id"],
                    error="expired: not picked up within schedule-to-start deadline",
                    retry=False,
                )
                _emit("mesh.task.expired", {"job_id": row["id"]})
                reaped += 1
        return reaped

    def orphan_tasks(self, registry: Any | None = None) -> list[MeshTask]:
        """Live targeted tasks whose node is gone/pruned.

        Without this, pruning or deregistering a node orphaned its
        targeted tasks forever — queued, invisible, never run.
        """
        registry = registry or self.registry
        if registry is None:
            raise ValueError("orphan_tasks needs a NodeRegistry")
        known = {n.node_id for n in registry.list_all()}
        rows = self.db.query(
            f"""SELECT * FROM {self.queue.TABLE}
                WHERE topic LIKE 'mesh:node:%'
                  AND status IN ('ready', 'leased')""")
        orphans = []
        for row in rows:
            topic = str(row["topic"])
            node_id = topic[len("mesh:node:"):]
            if node_id not in known:
                orphans.append(self._to_task(self.queue._to_job(row)))
        return orphans

    def retarget_orphans(self, registry: Any | None = None, *,
                         to_node: str | None = None) -> int:
        """Move orphaned targeted tasks to ``to_node`` or broadcast.

        Ready tasks only (leased orphans finish or expire first).
        Returns the count moved; envelope target_node is rewritten
        to match the new topic so payload and routing agree.
        """
        orphans = self.orphan_tasks(registry)
        moved = 0
        new_topic = (_node_topic(to_node) if to_node
                     else BROADCAST_TOPIC)
        for task in orphans:
            if task.status != "ready":
                continue
            row = self.db.query_one(
                f"SELECT payload FROM {self.queue.TABLE} WHERE id=?",
                (task.job_id,))
            payload = json.loads(row["payload"] or "{}") if row else {}
            payload["target_node"] = to_node
            cur = self.db.execute(
                f"""UPDATE {self.queue.TABLE}
                    SET topic=?, payload=?, updated_at=?
                    WHERE id=? AND status='ready'""",
                (new_topic, json.dumps(payload), time.time(),
                 task.job_id))
            moved += int(cur.rowcount or 0)
        if moved:
            _emit("mesh.task.orphans_retargeted",
                  {"moved": moved, "to_node": to_node})
        return moved

    # ── introspection ────────────────────────────────────────────────

    def pending_count(self, node_id: str | None = None) -> int:
        """Count ready tasks: one node's topics, or all mesh topics."""
        if node_id is None:
            rows = self.db.query(
                f"SELECT COUNT(*) AS n FROM {self.queue.TABLE} "
                "WHERE topic LIKE 'mesh:%' AND status='ready'"
            )
        else:
            rows = self.db.query(
                f"SELECT COUNT(*) AS n FROM {self.queue.TABLE} "
                "WHERE topic IN (?, ?) AND status='ready'",
                (_node_topic(node_id), BROADCAST_TOPIC),
            )
        return int(rows[0]["n"]) if rows else 0

    def stats(self) -> dict[str, Any]:
        """Flower-lite queue introspection: per-topic and total counts by
        status across all mesh topics."""
        rows = self.db.query(
            f"""SELECT topic, status, COUNT(*) AS n FROM {self.queue.TABLE}
                WHERE topic LIKE 'mesh:%'
                GROUP BY topic, status"""
        )
        topics: dict[str, dict[str, int]] = {}
        totals: dict[str, int] = {}
        for row in rows:
            topic = str(row["topic"])
            status = str(row["status"])
            n = int(row["n"])
            topics.setdefault(topic, {})[status] = n
            totals[status] = totals.get(status, 0) + n
        return {"topics": topics, "totals": totals}

    def list_live(self, node_id: str | None = None, limit: int = 50) -> list[MeshTask]:
        """Newest live (ready/leased) tasks, optionally scoped to a node."""
        if isinstance(limit, bool) or not isinstance(limit, int) \
                or limit < 1:
            raise ValueError("limit must be an integer >= 1")
        if node_id is None:
            clause = "topic LIKE 'mesh:%'"
            params: tuple[Any, ...] = ()
        else:
            clause = "topic IN (?, ?)"
            params = (_node_topic(node_id), BROADCAST_TOPIC)
        rows = self.db.query(
            f"""SELECT * FROM {self.queue.TABLE}
                WHERE {clause} AND status IN ('ready', 'leased')
                ORDER BY created_at DESC LIMIT ?""",
            (*params, limit),
        )
        return [self._to_task(self.queue._to_job(r)) for r in rows]

    @staticmethod
    def _to_task(job: Job) -> MeshTask:
        p = job.payload or {}
        return MeshTask(
            job_id=job.id,
            task_type=str(p.get("task_type") or ""),
            payload=dict(p.get("payload") or {}),
            target_node=p.get("target_node"),
            origin_node=str(p.get("origin_node") or ""),
            priority=job.priority,
            attempts=job.attempts,
            status=job.status,
            created_at=job.created_at,
            lease_token=str(getattr(job, "lease_token", "") or ""),
        )


class TransportTasks:
    """``MeshTasks``-shaped view over any task backend.

    :class:`~nomorals.workspace.spawn.HubEnvelopeRunner` and
    :func:`~nomorals.workspace.spawn.poll_and_execute` are written
    against the ``MeshTasks`` surface (``dispatch`` / ``poll`` /
    ``fail`` / ``complete`` / ``wait_for_result``) but take it as
    ``Any`` — this adapter lets them run unchanged over a
    :class:`~nomorals.mesh.transport.Transport` (local or HTTP hub)
    instead of only over a shared database.  That is the piece the
    vcpu-spawn round's "no real hub-HTTP end-to-end run" item was
    missing: the hub server and the HTTP client both existed, but
    nothing presented the client as the ``MeshTasks`` the spawn code
    expects.

    Options a backend cannot honour raise instead of being silently
    dropped: ``retry_policy`` / ``max_depth`` are ``MeshTasks``-only
    (the hub wire format has no field for them).  ``lease_seconds``
    is honoured by a local ``MeshTasks`` and is the hub's server-side
    default over HTTP.
    """

    def __init__(self, backend: Any) -> None:
        self.backend = backend

    def dispatch(
        self,
        task_type: str,
        payload: dict[str, Any] | None = None,
        *,
        origin_node: str,
        target_node: str | None = None,
        priority: int = 0,
        delay: float = 0.0,
        max_attempts: int = 5,
        dedupe_key: str | None = None,
        retry_policy: RetryPolicy | None = None,
        expire_after: float | None = None,
        target_capabilities: list[str] | None = None,
        target_labels: dict[str, str] | None = None,
        max_depth: int | None = None,
    ) -> str:
        if retry_policy is not None or max_depth is not None:
            if not isinstance(self.backend, MeshTasks):
                raise ValueError(
                    "retry_policy/max_depth need a local MeshTasks "
                    "backend; the hub transport does not support them")
        kwargs: dict[str, Any] = {
            "origin_node": origin_node, "target_node": target_node,
            "priority": priority, "delay": delay,
            "max_attempts": max_attempts, "dedupe_key": dedupe_key,
            "expire_after": expire_after,
            "target_capabilities": target_capabilities,
            "target_labels": target_labels,
        }
        if isinstance(self.backend, MeshTasks):
            if retry_policy is not None:
                kwargs["retry_policy"] = retry_policy
            if max_depth is not None:
                kwargs["max_depth"] = max_depth
        return str(self.backend.dispatch(task_type, payload, **kwargs))

    def poll(self, node_id: str, *, batch: int = 5,
             lease_seconds: float | None = None) -> list[MeshTask]:
        if isinstance(self.backend, MeshTasks):
            return self.backend.poll(node_id, batch=batch,
                                     lease_seconds=lease_seconds)
        return list(self.backend.poll(node_id, batch=batch))

    def fail(self, job_id: str, error: str = "",
             *, retry: bool = True) -> None:
        self.backend.fail(job_id, error, retry=retry)

    def complete(self, job_id: str, result: Any = None) -> None:
        self.backend.complete(job_id, result=result)

    def result(self, job_id: str) -> Any:
        return self.backend.result(job_id)

    def wait_for_result(self, job_id: str, timeout: float = 30.0) -> Any:
        wait = getattr(self.backend, "wait_for_result", None)
        if callable(wait):
            return wait(job_id, timeout=timeout)
        tasks = getattr(self.backend, "tasks", None)
        wait = getattr(tasks, "wait_for_result", None) if tasks else None
        if callable(wait):
            return wait(job_id, timeout=timeout)
        # Last resort: poll result().  Cannot distinguish an
        # unfinished task from one that finished with a None result —
        # transports with a real wait (HTTP hub, local queue) never
        # reach this branch.
        deadline = time.monotonic() + max(0.0, float(timeout))
        while True:
            result = self.backend.result(job_id)
            if result is not None:
                return result
            if time.monotonic() >= deadline:
                raise TimeoutError(
                    f"timed out waiting for task {job_id}")
            time.sleep(0.25)
