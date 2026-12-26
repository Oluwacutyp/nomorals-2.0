"""Mesh transports: how nodes talk to the shared mesh state.

The local transport shares one database (single machine, or a shared
volume). The transport interface is what a future HTTP transport (phone
polling a cloud endpoint) implements — same calls, remote execution.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from ..core.logging_setup import get_logger
from ..storage.db import Database
from .errors import MeshError, TaskNotFound
from .node import MeshNode, NodeRegistry
from .tasks import MeshTask, MeshTasks

_log = get_logger(__name__)

__all__ = ["Transport", "LocalTransport"]


class Transport(ABC):
    """What a mesh node needs from the outside world."""

    @abstractmethod
    def register(
        self, name: str, platform: str = "",
        capabilities: list[str] | None = None,
        node_id: str | None = None,
        labels: dict[str, str] | None = None,
    ) -> MeshNode:
        ...

    @abstractmethod
    def heartbeat(self, node_id: str,
                  info: dict[str, Any] | None = None) -> None:
        ...

    @abstractmethod
    def deregister(self, node_id: str) -> None:
        """Graceful leave: remove the node immediately."""

    @abstractmethod
    def active_nodes(self) -> list[MeshNode]:
        ...

    @abstractmethod
    def ping(self) -> float:
        """Liveness probe of the mesh backend. Returns round-trip seconds."""

    @abstractmethod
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
        expire_after: float | None = None,
        target_capabilities: list[str] | None = None,
        target_labels: dict[str, str] | None = None,
    ) -> str:
        """Queue a task.  ``dedupe_key`` makes dispatch idempotent;
        ``delay`` / ``max_attempts`` / ``expire_after`` / target
        selectors are honoured by every transport — a transport that
        silently dropped them would lie about the task it queued."""
        ...

    def wait_for_result(self, job_id: str, timeout: float = 30.0) -> Any:
        """Block until the task finishes; return its result.

        Default implementation polls :meth:`result` — it cannot tell
        an unfinished task from one that finished with a ``None``
        result, so a ``None`` result waits out the timeout.  Transports
        with a server-side wait (HTTP hub ``/mesh/wait``) or a local
        queue wait override this with the exact contract.
        Raises :exc:`TimeoutError` on timeout.
        """
        import time as _time

        deadline = _time.monotonic() + max(0.0, float(timeout))
        while True:
            result = self.result(job_id)
            if result is not None:
                return result
            if _time.monotonic() >= deadline:
                raise TimeoutError(
                    f"timed out waiting for task {job_id}")
            _time.sleep(0.25)

    @abstractmethod
    def poll(self, node_id: str, *, batch: int = 5,
             wait: float = 0.0) -> list[MeshTask]:
        """Claim tasks. ``wait`` > 0 long-polls: keep asking until tasks
        arrive or the deadline passes (near-instant dispatch without
        hammering the backend)."""

    @abstractmethod
    def complete(self, job_id: str, result: Any = None, *,
                 lease_token: str = "") -> Any:
        ...

    @abstractmethod
    def fail(self, job_id: str, error: str = "", *, retry: bool = True,
             lease_token: str = "") -> None:
        ...

    @abstractmethod
    def cancel(self, job_id: str) -> bool:
        """Cancel a live task. False when already terminal/missing."""

    @abstractmethod
    def result(self, job_id: str) -> Any:
        """Stored result of a finished task (None when unfinished)."""

    @abstractmethod
    def stats(self) -> dict[str, Any]:
        """Queue introspection: per-topic and total counts by status."""

    # ── wider surface: honest defaults, local transport overrides ──
    def all_nodes(self) -> list[MeshNode]:
        raise MeshError("transport does not expose all nodes")

    def suspect_nodes(self) -> list[MeshNode]:
        raise MeshError("transport does not expose suspect nodes")

    def task_heartbeat(self, job_id: str, node_id: str,
                       detail: dict[str, Any] | None = None) -> bool:
        raise MeshError("transport does not expose task heartbeats")

    def dead_tasks(self, limit: int = 100) -> list[MeshTask]:
        raise MeshError("transport does not expose dead-letter tasks")

    def retry_dead(self, job_id: str) -> bool:
        raise MeshError("transport does not expose dead-letter replay")

    def pending_count(self, node_id: str | None = None) -> int:
        raise MeshError("transport does not expose pending counts")

    def close(self) -> None:
        """Release transport resources. Default: nothing to release."""

    def __enter__(self) -> "Transport":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


class LocalTransport(Transport):
    """All nodes share one database. Production-grade on one machine;
    the reference implementation every remote transport must match."""

    def __init__(self, db: Database, *,
                 ensure_schema: bool = True) -> None:
        self.db = db
        self.nodes = NodeRegistry(db, ensure_schema=ensure_schema)
        self.tasks = MeshTasks(db, registry=self.nodes,
                               ensure_schema=ensure_schema)

    def register(
        self, name: str, platform: str = "",
        capabilities: list[str] | None = None,
        node_id: str | None = None,
        labels: dict[str, str] | None = None,
    ) -> MeshNode:
        return self.nodes.register(
            name, platform=platform, capabilities=capabilities,
            node_id=node_id, labels=labels
        )

    def heartbeat(self, node_id: str,
                  info: dict[str, Any] | None = None) -> None:
        self.nodes.heartbeat(node_id, info=info)

    def deregister(self, node_id: str) -> None:
        self.nodes.deregister(node_id)

    def active_nodes(self) -> list[MeshNode]:
        return self.nodes.list_active()

    def ping(self) -> float:
        import time
        start = time.perf_counter()
        self.db.query_one("SELECT 1 AS ok")
        return time.perf_counter() - start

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
        expire_after: float | None = None,
        target_capabilities: list[str] | None = None,
        target_labels: dict[str, str] | None = None,
    ) -> str:
        return self.tasks.dispatch(
            task_type, payload,
            origin_node=origin_node, target_node=target_node,
            priority=priority, delay=delay, max_attempts=max_attempts,
            dedupe_key=dedupe_key, expire_after=expire_after,
            target_capabilities=target_capabilities,
            target_labels=target_labels,
        )

    def poll(self, node_id: str, *, batch: int = 5,
             wait: float = 0.0) -> list[MeshTask]:
        if isinstance(wait, bool) or not isinstance(wait, (int, float)) \
                or wait != wait or wait in (float("inf"), float("-inf")) \
                or wait < 0:
            raise ValueError("wait must be a finite number >= 0")
        if wait > 0:
            import time
            deadline = time.monotonic() + wait
            while True:
                tasks = self.tasks.poll(node_id, batch=batch)
                if tasks:
                    return tasks
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return []
                time.sleep(min(0.25, remaining))
        return self.tasks.poll(node_id, batch=batch)

    def wait_for_result(self, job_id: str, timeout: float = 30.0) -> Any:
        """Exact wait: the local queue knows terminality (a ``None``
        result is a finished task, not an unfinished one)."""
        return self.tasks.wait_for_result(job_id, timeout=timeout)

    def all_nodes(self) -> list[MeshNode]:
        return self.nodes.list_all()

    def suspect_nodes(self) -> list[MeshNode]:
        return self.nodes.list_suspect()

    def task_heartbeat(self, job_id: str, node_id: str,
                       detail: dict[str, Any] | None = None) -> bool:
        return self.tasks.heartbeat(job_id, node_id, detail)

    def dead_tasks(self, limit: int = 100) -> list[MeshTask]:
        return self.tasks.dead(limit=limit)

    def retry_dead(self, job_id: str) -> bool:
        return self.tasks.retry_dead(job_id)

    def pending_count(self, node_id: str | None = None) -> int:
        return self.tasks.pending_count(node_id)

    def complete(self, job_id: str, result: Any = None, *,
                 lease_token: str = "") -> bool:
        return self.tasks.complete(job_id, result=result,
                                   lease_token=lease_token)

    def fail(self, job_id: str, error: str = "", *, retry: bool = True,
             lease_token: str = "") -> None:
        # Unknown job ids raise TaskNotFound, exactly like the
        # task layer and the HTTP transport — a silent no-op
        # reported as success was a lie about the queue.
        self.tasks.fail(job_id, error=error, retry=retry,
                        lease_token=lease_token)

    def cancel(self, job_id: str) -> bool:
        return self.tasks.cancel(job_id)

    def result(self, job_id: str) -> Any:
        return self.tasks.result(job_id)

    def stats(self) -> dict[str, Any]:
        return self.tasks.stats()
