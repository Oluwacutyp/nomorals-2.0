"""Multi-device sync: HLC-ordered, per-field last-write-wins replication.

Layer L5. Each device keeps a :class:`SyncStore` (versioned key-value with
tombstones). Devices exchange records with a hub; conflicts resolve by
hybrid-logical-clock ``(hlc_ts, hlc_count, device_id)`` — deterministic and
correct under phone clock skew — with per-field merging so concurrent edits
to different fields of one record both survive.
"""

from __future__ import annotations

from .engine import AutoSync, LocalPeer, SyncEngine, SyncPeer, SyncPreview, SyncResult
from .errors import SyncAuthError, SyncConnectionError, SyncError, SyncHubError
from .http_peer import HttpSyncPeer
from .store import SyncRecord, SyncStore

__all__ = [
    "AutoSync", "LocalPeer", "SyncEngine", "SyncPeer", "SyncPreview",
    "SyncResult", "SyncError", "SyncAuthError", "SyncConnectionError",
    "SyncHubError", "SyncRecord", "SyncStore", "HttpSyncPeer",
]

# Tier 3: sync namespaces — typed replicated state with visible conflicts.
from .namespaces import Conflict, Namespace, NamespaceSet, merge_namespaces

# Gapfix R2-39: namespace persistence on the sync store.
from .ns_store import (
    NS_KEY_PREFIX,
    load_set,
    load_set_from_peer,
    merge_peer_namespaces,
    ns_key,
    save_namespace,
)

__all__ += ["Conflict", "Namespace", "NamespaceSet", "merge_namespaces"]

__all__ += [
    "NS_KEY_PREFIX",
    "load_set",
    "load_set_from_peer",
    "merge_peer_namespaces",
    "ns_key",
    "save_namespace",
]

# Standalone surfaces: config (env caps), producers (real organ
# state), surface (construction + chat handler), jobs (interval
# job + live AutoSync), cli (nm sync main for cmdline dispatch).
from .config import SyncConfig
from .jobs import ensure_sync_job
from .surface import build_engine, build_session, control_sync, run_sync_tick

__all__ += [
    "SyncConfig", "ensure_sync_job", "build_engine", "build_session",
    "control_sync", "run_sync_tick",
]

# Corporation organ: pipeline departments, durable ledger, metrics,
# health, learning/evolution, parallel peer lanes, QA, standalone proof.
from .department import (
    PIPELINE as SYNC_PIPELINE,
)
from .department import (
    SPECIALISTS as SYNC_SPECIALISTS,
)
from .department import (
    health as sync_department_health,
)
from .department import (
    learning_stats as sync_learning_stats,
)
from .department import (
    metrics as sync_department_metrics,
)
from .department import (
    qa_self_check as sync_qa_self_check,
)
from .department import (
    run_sync_department,
    self_proof as sync_self_proof,
    sync_peers_parallel,
)

__all__ += [
    "SYNC_PIPELINE", "SYNC_SPECIALISTS", "run_sync_department",
    "sync_department_health", "sync_department_metrics",
    "sync_learning_stats", "sync_peers_parallel", "sync_qa_self_check",
    "sync_self_proof",
]
