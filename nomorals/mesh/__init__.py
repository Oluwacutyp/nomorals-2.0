"""Device mesh: phone-to-cloud worker coordination.

Layer L5. Lets the user's phone (Termux) and cloud nodes dispatch work to
each other and track presence via heartbeats.

The task queue reuses :class:`nomorals.storage.queue.WorkQueue` (durable,
leased, at-least-once). Node targeting is a payload field; a node polls for
tasks addressed to it, or untargeted (broadcast) tasks, which are claimed
by the first node that polls — work-stealing, not fan-out.

Presence is three-state (``ready`` → ``suspect`` → ``gone``), and tasks
support Temporal-style heartbeats, declarative retry policies, dedupe
keys, schedule-to-start expiry, and capability-aware routing.

Multi-box shard forwarding (``shard.py``) executes sharded state on
its HRW owner: node lease/heartbeat, forward-to-owner, inbox
replication/ack, rebalance handoff with epoch fencing — proven
in-process and over a 127.0.0.1 loopback socket.  Cross-machine,
the same contract rides the hub HTTP endpoints
(``shard_wire.py``: ``HubShardService`` behind ``/mesh/shard/*``,
``ShardWireTransport`` as the cluster client — lease fencing,
exactly-once ``msg_id`` dedupe and the owner lane preserved).
Production composition (``composition.py``) discovers peers
(explicit / ``NM_MESH_SHARD_PEERS`` / durable registry /
``NM_HUB_URL`` candidate), probes them in parallel, boot-attaches
the local box at hub start, and rides ``nm mesh shard
peers|status|attach|submit|get|ownership|membership|rebalance``.
The department corporation (``department.py``) owns
learning/health/QA/speed.
"""

from __future__ import annotations

from .errors import (
    AuthError,
    CircuitOpen,
    HubUnreachable,
    MeshError,
    NodeSuspect,
    NodeUnknown,
    PayloadTooLarge,
    TaskCancelled,
    TaskExpired,
    TaskNotFound,
    TransportError,
)
from .http_transport import (
    DEFAULT_RETRIES,
    DEFAULT_TIMEOUT,
    CircuitBreaker,
    HttpTransport,
)
from .node import MeshNode, NodeRegistry, format_nodes_table
from .tasks import (
    BROADCAST_TOPIC,
    MESH_MAX_PAYLOAD_BYTES,
    MeshTask,
    MeshTasks,
    RetryPolicy,
    format_tasks_table,
)
from .shard import (
    Envelope,
    LinkDown,
    Receipt,
    ShardBox,
    ShardCluster,
    StaleEpoch,
    rank_nodes,
    shard_for_key,
)
from .composition import (
    ShardComposition,
    attach_shard,
    compose_shard,
    discover_peers,
    parse_peers,
    probe_peers,
    register_peer,
    shard_status,
    unregister_peer,
)
from .shard_wire import HubShardService, ShardWireError, ShardWireTransport
from .transport import LocalTransport, Transport

__all__ = [
    "MeshError",
    "NodeUnknown",
    "NodeSuspect",
    "TransportError",
    "HubUnreachable",
    "AuthError",
    "CircuitOpen",
    "TaskNotFound",
    "TaskExpired",
    "TaskCancelled",
    "PayloadTooLarge",
    "MeshNode",
    "NodeRegistry",
    "format_nodes_table",
    "MeshTask",
    "MeshTasks",
    "RetryPolicy",
    "format_tasks_table",
    "BROADCAST_TOPIC",
    "MESH_MAX_PAYLOAD_BYTES",
    "Transport",
    "LocalTransport",
    "ShardBox",
    "ShardCluster",
    "Envelope",
    "Receipt",
    "LinkDown",
    "StaleEpoch",
    "shard_for_key",
    "rank_nodes",
    "HubShardService",
    "ShardWireTransport",
    "ShardComposition",
    "attach_shard",
    "compose_shard",
    "discover_peers",
    "parse_peers",
    "probe_peers",
    "register_peer",
    "unregister_peer",
    "shard_status",
    "ShardWireError",
    "HttpTransport",
    "CircuitBreaker",
    "DEFAULT_TIMEOUT",
    "DEFAULT_RETRIES",
]
