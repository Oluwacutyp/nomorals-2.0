"""Multi-box shard forwarding: the mesh department's execution core.

The mesh task queue (``tasks.py``) dispatches work to nodes; this
module is the other half a multi-box system needs — *state* sharded
across boxes, with every write executed by the shard's owner:

- **Ownership** — rendezvous (HRW) hashing: ``shard_for_key`` maps a
  key to a shard, weighted HRW ranks ready nodes per shard.  Every
  box with the same membership view computes the same owner and
  replica with no coordinator and no consensus round.  Adding a box
  moves only ~1/N of shards (HRW minimal movement).
- **Node lease / heartbeat** — each box keeps a durable membership
  view (node, lease deadline, weight).  Heartbeats renew + gossip;
  an expired lease removes the node from ownership ranking
  (suspect → gone is the registry's model; here expiry is what
  fences a dead owner out of routing).
- **Forward-to-owner** — ``submit`` on any box forwards the envelope
  to the shard owner (chain-forwarding with a hop bound if views
  disagree).  The owner assigns the per-shard sequence, applies
  exactly once (durable inbox dedupe by ``msg_id``), and returns an
  ack receipt.  Unreachable owner → durable outbox on the origin,
  ``retry_outbox`` after heal, dedupe makes retry safe.
- **Inbox replication / ack** — the owner replicates the applied
  envelope to the replica (next-ranked node), which stores a shadow
  inbox + KV and acks; the receipt says truthfully whether the
  replica acked.  Failed replication is queued and retried, never
  silently dropped.
- **Rebalance handoff** — membership change recomputes desired
  owners; a moving shard hands off snapshot (KV + applied seq +
  inbox ids) at ``epoch+1``, the new owner installs it, the old
  owner marks itself former and rejects stale-epoch writes
  (fencing).  A dead owner is replaced by replica promotion; if no
  replica copy exists the receipt/report says ``data_gap=True``
  instead of pretending the state survived.
- **Speed / fairness** — ``submit_many`` runs shard groups in
  parallel (per-shard FIFO order preserved, different shards never
  queue behind each other), owner-priority groups schedule first,
  width adapts to profile/env (``NM_MESH_SHARD_WORKERS``) while
  capability (shards, replication, payload) never designs down.
  The owner may force an owner per submit/rebalance (sovereignty
  over HRW) and set payload caps to 0 = unlimited.
- **Learning** — outcomes recorded through
  ``nomorals.core.department_learning`` under true labels: applied
  = success, handler/link failure = failure, stale-epoch /
  unreachable-owner queueing = denied access-path, never success.
- **Standalone** — ``python -m nomorals.mesh.shard
  health|qa|speed|demo|learning`` runs a 3-box in-process cluster
  plus a real 127.0.0.1 loopback-socket forward.  No credentials,
  no external network, no shared database: each box owns its
  SQLite store, exactly as separate machines would.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import socket
import sqlite3
import threading
import time
import uuid
from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable

from .errors import MeshError, PayloadTooLarge

__all__ = [
    "SCHEMA", "SPECIALISTS", "TOOL_SPEC", "ShardBox", "ShardCluster",
    "Envelope", "Receipt", "LinkDown", "StaleEpoch", "shard_for_key",
    "rank_nodes", "shard_sizing", "record_shard_outcome",
    "learning_stats", "health", "qa_self_check", "speed_proof",
    "demo", "main",
]

SCHEMA = "mesh-shard/1"
DEFAULT_SHARDS = 64
MAX_HOPS = 4

SPECIALISTS = (
    {"name": "ownership", "responsibility":
     "HRW shard→owner/replica ranking, minimal movement",
     "entrypoint": "nomorals.mesh.shard.rank_nodes"},
    {"name": "membership-lease", "responsibility":
     "heartbeat/lease membership view per box, expiry fencing",
     "entrypoint": "nomorals.mesh.shard.ShardBox.heartbeat"},
    {"name": "forward-to-owner", "responsibility":
     "envelope forwarding, chain-forward, durable outbox retry",
     "entrypoint": "nomorals.mesh.shard.ShardBox.submit"},
    {"name": "inbox-replication", "responsibility":
     "exactly-once inbox, per-shard seq, replica shadow + ack",
     "entrypoint": "nomorals.mesh.shard.ShardBox.accept"},
    {"name": "rebalance-handoff", "responsibility":
     "snapshot handoff at epoch+1, stale-owner fencing, "
     "replica promotion with honest data_gap",
     "entrypoint": "nomorals.mesh.shard.ShardCluster.rebalance"},
    {"name": "learning-qa", "responsibility":
     "true-label outcomes, health/QA/speed standalone proof",
     "entrypoint": "nomorals.mesh.shard.qa_self_check"},
)

TOOL_SPEC = {
    "name": "mesh_shard",
    "description": "Multi-box shard forwarding: submit a key/payload "
                   "to its shard owner, inspect ownership/membership, "
                   "rebalance, health/QA/speed proof.",
    "actions": ["submit", "submit_many", "get", "ownership",
                "membership", "rebalance", "retry_outbox",
                "health", "qa", "speed", "demo", "learning"],
    "department": "mesh",
}


class LinkDown(MeshError):
    code = "shard_link_down"
    retryable = True


class StaleEpoch(MeshError):
    code = "shard_stale_epoch"
    retryable = True


def record_shard_outcome(action: str, success: bool, *,
                         detail: str = "",
                         latency_ms: float | None = None,
                         status: str | None = None) -> dict[str, Any]:
    """True-label department learning, fail-open."""
    try:
        from ..core.department_learning import record_outcome
        return record_outcome("mesh", action, success, detail=detail,
                              latency_ms=latency_ms, status=status)
    except Exception:  # noqa: BLE001 - learning never breaks mesh
        return {"recorded": False, "department": "mesh",
                "action": action}


def learning_stats() -> dict[str, Any]:
    try:
        from ..core.department_learning import (
            department_learning_stats, evolution_targets)
        return {"stats": department_learning_stats("mesh"),
                "evolution_targets": [
                    t for t in evolution_targets()
                    if t.get("department") == "mesh"]}
    except Exception as exc:  # noqa: BLE001
        return {"stats": {}, "evolution_targets": [],
                "error": f"{type(exc).__name__}: {exc}"}


def shard_sizing() -> dict[str, Any]:
    """Parallel width: owner env pin > profile sizing > base.

    Capability (shard count, replication, payload) is invariant;
    only scheduling width adapts.
    """
    raw = (os.environ.get("NM_MESH_SHARD_WORKERS") or "").strip()
    if raw:
        try:
            return {"workers": max(1, int(raw)),
                    "source": "env NM_MESH_SHARD_WORKERS"}
        except ValueError:
            pass
    try:
        from ..core.runtune import build_tune
        width = build_tune(None, environ={}).sizing.group_actor_parallelism
        return {"workers": max(2, int(width)),
                "source": "runtime tune sizing envelope"}
    except Exception:  # noqa: BLE001 - sizing falls back, never breaks
        return {"workers": 8, "source": "base"}


def _payload_limit() -> int:
    raw = (os.environ.get("NM_MESH_SHARD_MAX_PAYLOAD_BYTES")
           or "").strip()
    if not raw:
        return 1024 * 1024
    try:
        return max(0, int(raw))
    except ValueError:
        return 1024 * 1024


def shard_for_key(key: str, shard_count: int = DEFAULT_SHARDS) -> int:
    if shard_count < 1:
        raise ValueError("shard_count must be >= 1")
    digest = hashlib.sha256(str(key).encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") % shard_count


def rank_nodes(shard: int, nodes: list[tuple[str, float]]) -> list[str]:
    """Weighted rendezvous ranking: owner first, replica second.

    Score ``-ln(u)/weight`` (u from sha256(shard:node)) — the
    classic HRW form where higher weight wins proportionally more
    shards and removing a node only remaps its own shards.
    """
    scored = []
    for node_id, weight in nodes:
        w = float(weight) if weight and float(weight) > 0 else 1.0
        digest = hashlib.sha256(
            f"shard:{shard}:{node_id}".encode("utf-8")).digest()
        u = (int.from_bytes(digest[:8], "big") + 1) / (2 ** 64 + 1)
        scored.append((-math.log(u) / w, node_id))
    scored.sort()
    return [node_id for _score, node_id in scored]


@dataclass
class Envelope:
    msg_id: str
    key: str
    payload: dict[str, Any]
    origin: str
    shard: int
    epoch: int = 0          # 0 = origin does not know; owner fences
    hops: int = 0
    owner_priority: bool = False
    force_owner: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"msg_id": self.msg_id, "key": self.key,
                "payload": self.payload, "origin": self.origin,
                "shard": self.shard, "epoch": self.epoch,
                "hops": self.hops,
                "owner_priority": self.owner_priority,
                "force_owner": self.force_owner}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Envelope":
        return cls(msg_id=str(data["msg_id"]), key=str(data["key"]),
                   payload=dict(data.get("payload") or {}),
                   origin=str(data.get("origin") or ""),
                   shard=int(data["shard"]),
                   epoch=int(data.get("epoch") or 0),
                   hops=int(data.get("hops") or 0),
                   owner_priority=bool(data.get("owner_priority")),
                   force_owner=str(data.get("force_owner") or ""))


@dataclass
class Receipt:
    msg_id: str
    shard: int
    owner: str
    state: str              # applied|duplicate|queued|failed|rejected
    seq: int = 0
    epoch: int = 0
    replica: str = ""
    replica_acked: bool = False
    duplicate: bool = False
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"msg_id": self.msg_id, "shard": self.shard,
                "owner": self.owner, "state": self.state,
                "seq": self.seq, "epoch": self.epoch,
                "replica": self.replica,
                "replica_acked": self.replica_acked,
                "duplicate": self.duplicate, "detail": self.detail}


_SCHEMA = """
CREATE TABLE IF NOT EXISTS mesh_shard_membership (
    node_id TEXT PRIMARY KEY, lease_until REAL NOT NULL DEFAULT 0,
    heartbeat_at REAL NOT NULL DEFAULT 0, weight REAL NOT NULL DEFAULT 1,
    state TEXT NOT NULL DEFAULT 'ready');
CREATE TABLE IF NOT EXISTS mesh_shard_state (
    shard INTEGER PRIMARY KEY, epoch INTEGER NOT NULL DEFAULT 1,
    owner TEXT NOT NULL DEFAULT '', applied_seq INTEGER NOT NULL DEFAULT 0,
    role TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS mesh_shard_inbox (
    msg_id TEXT PRIMARY KEY, shard INTEGER NOT NULL, seq INTEGER NOT NULL DEFAULT 0,
    key TEXT NOT NULL, payload TEXT NOT NULL DEFAULT '{}',
    origin TEXT NOT NULL DEFAULT '', epoch INTEGER NOT NULL DEFAULT 0,
    state TEXT NOT NULL DEFAULT 'applied',
    replica_acked INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS idx_mesh_shard_inbox_shard
    ON mesh_shard_inbox(shard, seq);
CREATE TABLE IF NOT EXISTS mesh_shard_kv (
    shard INTEGER NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL DEFAULT '{}',
    seq INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (shard, key));
CREATE TABLE IF NOT EXISTS mesh_shard_outbox (
    msg_id TEXT PRIMARY KEY, envelope TEXT NOT NULL, target TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT 'forward', state TEXT NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0, last_error TEXT NOT NULL DEFAULT '');
"""


class ShardBox:
    """One box: durable membership/inbox/KV/outbox + shard execution."""

    def __init__(self, node_id: str, db_path: str = ":memory:", *,
                 shard_count: int = DEFAULT_SHARDS,
                 lease_seconds: float = 30.0, weight: float = 1.0,
                 handler: Callable[..., Any] | None = None,
                 clock: Callable[[], float] = time.time) -> None:
        if not node_id:
            raise ValueError("node_id is required")
        self.node_id = node_id
        self.shard_count = shard_count
        self.lease_seconds = float(lease_seconds)
        self.weight = float(weight) if weight and weight > 0 else 1.0
        self.handler = handler
        self.clock = clock
        self.cluster: ShardCluster | None = None
        self._lock = threading.RLock()
        self._shard_locks: dict[int, threading.Lock] = {}
        self._db = sqlite3.connect(db_path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        if db_path != ":memory:":
            self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(_SCHEMA)
        self._db.commit()
        self._metrics = {"submitted": 0, "forwarded": 0, "applied": 0,
                         "duplicates": 0, "replicated": 0,
                         "queued": 0, "rejected_stale": 0,
                         "handoffs_in": 0, "handoffs_out": 0}

    # ── membership / lease ───────────────────────────────────────────

    def _now(self) -> float:
        return float(self.clock())

    def _record_member(self, node_id: str, lease_until: float,
                       weight: float, state: str = "ready") -> None:
        with self._lock:
            if state == "ready":
                # Stale gossip must not fence a fresher lease: a
                # peer's old view of a node never overwrites a
                # later lease deadline we already heard directly.
                row = self._db.execute(
                    "SELECT lease_until, state FROM "
                    "mesh_shard_membership WHERE node_id=?",
                    (node_id,)).fetchone()
                if (row is not None and row["state"] == "ready"
                        and float(row["lease_until"]) > lease_until):
                    return
            self._db.execute(
                """INSERT INTO mesh_shard_membership
                   (node_id, lease_until, heartbeat_at, weight, state)
                   VALUES (?,?,?,?,?)
                   ON CONFLICT(node_id) DO UPDATE SET
                     lease_until=excluded.lease_until,
                     heartbeat_at=excluded.heartbeat_at,
                     weight=excluded.weight, state=excluded.state""",
                (node_id, lease_until, self._now(), weight, state))
            self._db.commit()

    def heartbeat(self, *, gossip: bool = True) -> float:
        """Renew own lease and gossip it to reachable peers."""
        lease_until = self._now() + self.lease_seconds
        self._record_member(self.node_id, lease_until, self.weight)
        if gossip and self.cluster is not None:
            self.cluster.gossip_membership(
                self.node_id, lease_until, self.weight, "ready")
        return lease_until

    def leave(self) -> None:
        """Graceful leave: mark gone locally + gossip, then peers
        rebalance away from this box."""
        self._record_member(self.node_id, 0.0, self.weight, "gone")
        if self.cluster is not None:
            self.cluster.gossip_membership(
                self.node_id, 0.0, self.weight, "gone")

    def membership(self) -> list[dict[str, Any]]:
        now = self._now()
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM mesh_shard_membership "
                "ORDER BY node_id").fetchall()
        return [{"node_id": r["node_id"],
                 "lease_until": r["lease_until"],
                 "weight": r["weight"],
                 "state": ("ready" if r["state"] == "ready"
                           and r["lease_until"] > now else
                           "expired" if r["state"] == "ready"
                           else r["state"]),
                 "ready": bool(r["state"] == "ready"
                               and r["lease_until"] > now)}
                for r in rows]

    def ready_nodes(self) -> list[tuple[str, float]]:
        return [(m["node_id"], m["weight"])
                for m in self.membership() if m["ready"]]

    def ranking(self, shard: int) -> list[str]:
        return rank_nodes(shard, self.ready_nodes())

    def owner_of(self, shard: int) -> str:
        ranked = self.ranking(shard)
        return ranked[0] if ranked else ""

    # ── shard state ──────────────────────────────────────────────────

    def _state(self, shard: int) -> dict[str, Any]:
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM mesh_shard_state WHERE shard=?",
                (shard,)).fetchone()
        if row is None:
            return {"shard": shard, "epoch": 1, "owner": "",
                    "applied_seq": 0, "role": ""}
        return dict(row)

    def _set_state(self, shard: int, *, epoch: int, owner: str,
                   applied_seq: int, role: str) -> None:
        with self._lock:
            self._db.execute(
                """INSERT INTO mesh_shard_state
                   (shard, epoch, owner, applied_seq, role)
                   VALUES (?,?,?,?,?)
                   ON CONFLICT(shard) DO UPDATE SET
                     epoch=excluded.epoch, owner=excluded.owner,
                     applied_seq=excluded.applied_seq,
                     role=excluded.role""",
                (shard, epoch, owner, applied_seq, role))
            self._db.commit()

    def ownership(self) -> list[dict[str, Any]]:
        out = []
        for shard in range(self.shard_count):
            ranked = self.ranking(shard)
            state = self._state(shard)
            out.append({"shard": shard,
                        "owner": ranked[0] if ranked else "",
                        "replica": ranked[1] if len(ranked) > 1 else "",
                        "epoch": state["epoch"],
                        "recorded_owner": state["owner"],
                        "role_here": state["role"],
                        "applied_seq": state["applied_seq"]})
        return out

    def _shard_lock(self, shard: int) -> threading.Lock:
        with self._lock:
            return self._shard_locks.setdefault(shard, threading.Lock())

    # ── submit / forward ─────────────────────────────────────────────

    def submit(self, key: str, payload: dict[str, Any] | None = None,
               *, msg_id: str | None = None,
               owner_priority: bool = False,
               force_owner: str = "",
               _learn: bool = True) -> Receipt:
        started = time.perf_counter()
        payload = dict(payload or {})
        size = len(json.dumps(payload, default=str))
        limit = _payload_limit()
        if limit and size > limit:
            record_shard_outcome("shard_submit", False,
                                 detail="payload too large",
                                 status="denied")
            raise PayloadTooLarge(
                f"shard payload is {size} bytes (limit {limit}); "
                f"NM_MESH_SHARD_MAX_PAYLOAD_BYTES=0 is unlimited")
        env = Envelope(msg_id=msg_id or uuid.uuid4().hex, key=str(key),
                       payload=payload, origin=self.node_id,
                       shard=shard_for_key(str(key), self.shard_count),
                       owner_priority=owner_priority,
                       force_owner=force_owner)
        self._metrics["submitted"] += 1
        receipt = self._route(env)
        latency = (time.perf_counter() - started) * 1000
        if not _learn:
            return receipt
        if receipt.state in ("applied", "duplicate"):
            record_shard_outcome("shard_submit", True,
                                 latency_ms=latency)
        elif receipt.state == "queued":
            record_shard_outcome(
                "shard_submit", False, detail=receipt.detail,
                latency_ms=latency, status="denied")
        else:
            record_shard_outcome("shard_submit", False,
                                 detail=receipt.detail,
                                 latency_ms=latency, status="errored")
        return receipt

    def _route(self, env: Envelope) -> Receipt:
        ranked = self.ranking(env.shard)
        owner = env.force_owner or (ranked[0] if ranked else "")
        if not owner:
            return self._queue(env, "", "no ready node owns shard")
        if owner == self.node_id:
            return self.accept(env)
        if self.cluster is None:
            return self._queue(env, owner, "no cluster transport")
        self._metrics["forwarded"] += 1
        try:
            return self.cluster.deliver(self.node_id, owner, env)
        except PayloadTooLarge:
            raise  # a verdict, not a blip: queueing would retry forever
        except MeshError as exc:
            # LinkDown / StaleEpoch / auth / wire errors: queue in
            # the durable outbox with the true reason; retry_outbox
            # heals it and msg_id dedupe makes the retry safe.
            return self._queue(env, owner, str(exc))

    def _queue(self, env: Envelope, target: str,
               detail: str) -> Receipt:
        with self._lock:
            self._db.execute(
                """INSERT INTO mesh_shard_outbox
                   (msg_id, envelope, target, kind, state, attempts,
                    last_error) VALUES (?,?,?,'forward','pending',1,?)
                   ON CONFLICT(msg_id) DO UPDATE SET
                     attempts=attempts+1, last_error=excluded.last_error,
                     target=excluded.target""",
                (env.msg_id, json.dumps(env.to_dict()), target, detail))
            self._db.commit()
        self._metrics["queued"] += 1
        return Receipt(msg_id=env.msg_id, shard=env.shard,
                       owner=target, state="queued", detail=detail)

    def retry_outbox(self) -> list[Receipt]:
        """Re-forward pending outbox envelopes (dedupe-safe)."""
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM mesh_shard_outbox WHERE state='pending' "
                "ORDER BY rowid").fetchall()
        receipts = []
        for row in rows:
            env = Envelope.from_dict(json.loads(row["envelope"]))
            if row["kind"] == "replicate":
                stored = json.loads(row["envelope"])
                ok = self._replicate(
                    env, int(stored.get("_seq") or 0), row["target"],
                    epoch=int(stored.get("_epoch") or 0))
                receipts.append(Receipt(
                    msg_id=env.msg_id, shard=env.shard,
                    owner=self.node_id,
                    state="applied" if ok else "queued",
                    replica=row["target"], replica_acked=ok))
                continue
            receipt = self._route(env)
            if receipt.state in ("applied", "duplicate"):
                with self._lock:
                    self._db.execute(
                        "UPDATE mesh_shard_outbox SET state='done' "
                        "WHERE msg_id=?", (env.msg_id,))
                    self._db.commit()
            receipts.append(receipt)
        return receipts

    def pending_outbox(self) -> int:
        with self._lock:
            row = self._db.execute(
                "SELECT COUNT(*) AS n FROM mesh_shard_outbox "
                "WHERE state='pending'").fetchone()
        return int(row["n"])

    # ── owner execution ──────────────────────────────────────────────

    def accept(self, env: Envelope) -> Receipt:
        """Execute an envelope as shard owner (exactly once)."""
        state = self._state(env.shard)
        # Fencing: a write carrying an old epoch (stale owner view)
        # is rejected, never applied over the new owner's state.
        if env.epoch and env.epoch < state["epoch"]:
            self._metrics["rejected_stale"] += 1
            record_shard_outcome("shard_accept", False,
                                 detail=f"stale epoch {env.epoch} < "
                                        f"{state['epoch']}",
                                 status="denied")
            raise StaleEpoch(
                f"shard {env.shard} epoch {env.epoch} is stale; "
                f"current epoch {state['epoch']} owner "
                f"{state['owner'] or self.owner_of(env.shard)}")
        ranked = self.ranking(env.shard)
        owner = env.force_owner or (ranked[0] if ranked else "")
        if owner and owner != self.node_id and env.hops < MAX_HOPS:
            # Views disagree / I am a former owner: chain-forward.
            env.hops += 1
            if self.cluster is not None:
                try:
                    return self.cluster.deliver(self.node_id, owner, env)
                except (StaleEpoch, PayloadTooLarge):
                    raise  # fencing/size verdicts are never bypassed
                except MeshError:
                    if state["role"] == "former":
                        raise
            elif state["role"] == "former":
                raise LinkDown(f"former owner cannot reach {owner}")
        with self._shard_lock(env.shard):
            receipt = self._apply(env, ranked)
        # Replication runs OUTSIDE the shard lock: the replica ack
        # needs the replica's shard lock, and two boxes replicating
        # to each other for the same shard would otherwise deadlock
        # cross-machine (each holding its lock, each waiting on the
        # other's).  The apply is already durable + deduped, so a
        # concurrent duplicate can safely re-drive replication.
        replica = receipt.replica
        if (receipt.state in ("applied", "duplicate")
                and replica and replica != self.node_id
                and not receipt.replica_acked):
            receipt.replica_acked = self._replicate(
                env, receipt.seq, replica, epoch=receipt.epoch)
            if receipt.replica_acked:
                with self._lock:
                    self._db.execute(
                        "UPDATE mesh_shard_inbox SET replica_acked=1 "
                        "WHERE msg_id=?", (env.msg_id,))
                    self._db.commit()
        return receipt

    def _apply(self, env: Envelope, ranked: list[str]) -> Receipt:
        with self._lock:
            existing = self._db.execute(
                "SELECT * FROM mesh_shard_inbox WHERE msg_id=?",
                (env.msg_id,)).fetchone()
        if existing is not None and existing["state"] in (
                "applied", "replica"):
            self._metrics["duplicates"] += 1
            return Receipt(
                msg_id=env.msg_id, shard=env.shard,
                owner=self.node_id, state="duplicate",
                seq=int(existing["seq"]),
                epoch=int(existing["epoch"]),
                replica=(ranked[1] if len(ranked) > 1 else ""),
                duplicate=True,
                replica_acked=bool(existing["replica_acked"]))
        state = self._state(env.shard)
        seq = int(state["applied_seq"]) + 1
        epoch = max(int(state["epoch"]), env.epoch or 0, 1)
        try:
            if self.handler is not None:
                self.handler(env.key, env.payload,
                             {"shard": env.shard, "seq": seq,
                              "msg_id": env.msg_id,
                              "origin": env.origin})
            with self._lock:
                self._db.execute(
                    """INSERT INTO mesh_shard_kv (shard, key, value, seq)
                       VALUES (?,?,?,?)
                       ON CONFLICT(shard, key) DO UPDATE SET
                         value=excluded.value, seq=excluded.seq
                       WHERE excluded.seq > mesh_shard_kv.seq""",
                    (env.shard, env.key,
                     json.dumps(env.payload, default=str), seq))
                self._db.execute(
                    """INSERT INTO mesh_shard_inbox
                       (msg_id, shard, seq, key, payload, origin, epoch,
                        state, replica_acked, created_at)
                       VALUES (?,?,?,?,?,?,?,'applied',0,?)
                       ON CONFLICT(msg_id) DO UPDATE SET
                         seq=excluded.seq, state='applied',
                         epoch=excluded.epoch""",
                    (env.msg_id, env.shard, seq, env.key,
                     json.dumps(env.payload, default=str), env.origin,
                     epoch, self._now()))
                self._db.commit()
            self._set_state(env.shard, epoch=epoch, owner=self.node_id,
                            applied_seq=seq, role="owner")
        except Exception as exc:  # noqa: BLE001 - receipt, not crash
            record_shard_outcome("shard_apply", False,
                                 detail=f"{type(exc).__name__}: {exc}",
                                 status="errored")
            return Receipt(msg_id=env.msg_id, shard=env.shard,
                           owner=self.node_id, state="failed",
                           epoch=epoch,
                           detail=f"{type(exc).__name__}: {exc}")
        self._metrics["applied"] += 1
        # replica_acked is filled by accept() after the shard lock
        # is released (see there: cross-box replication deadlock).
        return Receipt(msg_id=env.msg_id, shard=env.shard,
                       owner=self.node_id, state="applied", seq=seq,
                       epoch=epoch,
                       replica=(ranked[1] if len(ranked) > 1 else ""),
                       replica_acked=False)

    def _replicate(self, env: Envelope, seq: int, replica: str,
                   epoch: int = 0) -> bool:
        if self.cluster is None:
            return False
        try:
            ack = self.cluster.deliver_replica(
                self.node_id, replica, env, seq, epoch)
        except MeshError as exc:
            with self._lock:
                self._db.execute(
                    """INSERT INTO mesh_shard_outbox
                       (msg_id, envelope, target, kind, state, attempts,
                        last_error)
                       VALUES (?,?,?,'replicate','pending',1,?)
                       ON CONFLICT(msg_id) DO UPDATE SET
                         attempts=attempts+1,
                         last_error=excluded.last_error""",
                    (env.msg_id + ":replica",
                     json.dumps({**env.to_dict(), "_seq": seq,
                                 "_epoch": epoch}),
                     replica, str(exc)))
                self._db.commit()
            record_shard_outcome("shard_replicate", False,
                                 detail=str(exc), status="denied")
            return False
        if ack:
            self._metrics["replicated"] += 1
            with self._lock:
                self._db.execute(
                    "UPDATE mesh_shard_outbox SET state='done' "
                    "WHERE msg_id=?", (env.msg_id + ":replica",))
                self._db.commit()
            record_shard_outcome("shard_replicate", True)
        return bool(ack)

    def receive_replica(self, env: Envelope, seq: int,
                        epoch: int = 0) -> bool:
        """Store shadow inbox + KV; ack.  Idempotent by msg_id."""
        with self._shard_lock(env.shard):
            with self._lock:
                self._db.execute(
                    """INSERT INTO mesh_shard_inbox
                       (msg_id, shard, seq, key, payload, origin, epoch,
                        state, replica_acked, created_at)
                       VALUES (?,?,?,?,?,?,?,'replica',1,?)
                       ON CONFLICT(msg_id) DO NOTHING""",
                    (env.msg_id, env.shard, seq, env.key,
                     json.dumps(env.payload, default=str), env.origin,
                     epoch or env.epoch, self._now()))
                self._db.execute(
                    """INSERT INTO mesh_shard_kv (shard, key, value, seq)
                       VALUES (?,?,?,?)
                       ON CONFLICT(shard, key) DO UPDATE SET
                         value=excluded.value, seq=excluded.seq
                       WHERE excluded.seq > mesh_shard_kv.seq""",
                    (env.shard, env.key,
                     json.dumps(env.payload, default=str), seq))
                self._db.commit()
            state = self._state(env.shard)
            if seq > int(state["applied_seq"]):
                self._set_state(
                    env.shard, epoch=max(int(state["epoch"]), epoch, 1),
                    owner=state["owner"], applied_seq=seq,
                    role=state["role"] or "replica")
        return True

    def get(self, key: str) -> dict[str, Any] | None:
        shard = shard_for_key(str(key), self.shard_count)
        with self._lock:
            row = self._db.execute(
                "SELECT value, seq FROM mesh_shard_kv "
                "WHERE shard=? AND key=?", (shard, str(key))).fetchone()
        if row is None:
            return None
        return {"key": str(key), "shard": shard,
                "value": json.loads(row["value"]), "seq": row["seq"],
                "node": self.node_id}

    # ── handoff ──────────────────────────────────────────────────────

    def snapshot(self, shard: int) -> dict[str, Any]:
        state = self._state(shard)
        with self._lock:
            kv = self._db.execute(
                "SELECT key, value, seq FROM mesh_shard_kv "
                "WHERE shard=?", (shard,)).fetchall()
            inbox = self._db.execute(
                "SELECT msg_id, seq, key, payload, origin, epoch, state "
                "FROM mesh_shard_inbox WHERE shard=? ORDER BY seq",
                (shard,)).fetchall()
        return {"shard": shard, "epoch": int(state["epoch"]),
                "applied_seq": int(state["applied_seq"]),
                "from": self.node_id,
                "kv": [dict(r) for r in kv],
                "inbox": [dict(r) for r in inbox]}

    def install_handoff(self, snap: dict[str, Any]) -> dict[str, Any]:
        shard = int(snap["shard"])
        with self._shard_lock(shard):
            state = self._state(shard)
            new_epoch = max(int(snap["epoch"]), int(state["epoch"])) + 1
            with self._lock:
                for row in snap.get("kv") or []:
                    self._db.execute(
                        """INSERT INTO mesh_shard_kv
                           (shard, key, value, seq) VALUES (?,?,?,?)
                           ON CONFLICT(shard, key) DO UPDATE SET
                             value=excluded.value, seq=excluded.seq
                           WHERE excluded.seq >= mesh_shard_kv.seq""",
                        (shard, row["key"], row["value"], row["seq"]))
                for row in snap.get("inbox") or []:
                    self._db.execute(
                        """INSERT INTO mesh_shard_inbox
                           (msg_id, shard, seq, key, payload, origin,
                            epoch, state, replica_acked, created_at)
                           VALUES (?,?,?,?,?,?,?,'applied',1,?)
                           ON CONFLICT(msg_id) DO NOTHING""",
                        (row["msg_id"], shard, row["seq"], row["key"],
                         row["payload"], row["origin"], new_epoch,
                         self._now()))
                self._db.commit()
            applied = max(int(snap.get("applied_seq") or 0),
                          int(state["applied_seq"]))
            self._set_state(shard, epoch=new_epoch, owner=self.node_id,
                            applied_seq=applied, role="owner")
        self._metrics["handoffs_in"] += 1
        record_shard_outcome("shard_handoff_in", True)
        return {"shard": shard, "owner": self.node_id,
                "epoch": new_epoch, "applied_seq": applied,
                "data_gap": False}

    def mark_handed_off(self, shard: int, new_epoch: int,
                        new_owner: str) -> None:
        state = self._state(shard)
        self._set_state(shard, epoch=max(new_epoch, int(state["epoch"])),
                        owner=new_owner,
                        applied_seq=int(state["applied_seq"]),
                        role="former")
        self._metrics["handoffs_out"] += 1
        record_shard_outcome("shard_handoff_out", True)

    def promote_from_replica(self, shard: int,
                             known_epoch: int = 0) -> dict[str, Any]:
        """Dead-owner promotion: shadow copy becomes the truth, or
        an honest data_gap when no shadow ever landed here."""
        with self._shard_lock(shard):
            state = self._state(shard)
            with self._lock:
                n = self._db.execute(
                    "SELECT COUNT(*) AS n FROM mesh_shard_inbox "
                    "WHERE shard=?", (shard,)).fetchone()["n"]
            new_epoch = max(int(state["epoch"]), known_epoch) + 1
            self._set_state(shard, epoch=new_epoch, owner=self.node_id,
                            applied_seq=int(state["applied_seq"]),
                            role="owner")
        result = {"shard": shard, "owner": self.node_id,
                  "epoch": new_epoch,
                  "applied_seq": int(state["applied_seq"]),
                  "data_gap": int(n) == 0
                  and int(state["applied_seq"]) == 0,
                  "promoted": True}
        record_shard_outcome(
            "shard_promote", not result["data_gap"],
            detail="data_gap: no replica copy" if result["data_gap"]
            else "", status="errored" if result["data_gap"] else None)
        return result

    def metrics(self) -> dict[str, Any]:
        with self._lock:
            inbox = self._db.execute(
                "SELECT state, COUNT(*) AS n FROM mesh_shard_inbox "
                "GROUP BY state").fetchall()
            kv = self._db.execute(
                "SELECT COUNT(*) AS n FROM mesh_shard_kv").fetchone()
        return {"node_id": self.node_id, **self._metrics,
                "inbox": {r["state"]: r["n"] for r in inbox},
                "kv_keys": int(kv["n"]),
                "pending_outbox": self.pending_outbox(),
                "membership": self.membership()}

    def close(self) -> None:
        with self._lock:
            self._db.close()


class ShardCluster:
    """In-process transport between boxes (partitionable for proof).

    This is the loopback/in-process transport: delivery is a direct
    method call on the peer box, links can be cut/healed, and the
    same envelope/receipt contract is what a network transport
    carries (see :class:`LoopbackLink` for the socket form).
    """

    def __init__(self, boxes: list[ShardBox],
                 shard_count: int = DEFAULT_SHARDS) -> None:
        self.boxes = {b.node_id: b for b in boxes}
        self.shard_count = shard_count
        self._cut: set[frozenset] = set()
        for box in boxes:
            box.cluster = self
            box.shard_count = shard_count

    def add(self, box: ShardBox) -> None:
        box.cluster = self
        box.shard_count = self.shard_count
        self.boxes[box.node_id] = box
        box.heartbeat()
        for peer in self.boxes.values():
            if peer.node_id != box.node_id:
                peer.heartbeat()

    def cut(self, a: str, b: str) -> None:
        self._cut.add(frozenset((a, b)))

    def heal(self, a: str | None = None, b: str | None = None) -> None:
        if a and b:
            self._cut.discard(frozenset((a, b)))
        else:
            self._cut.clear()

    def _check_link(self, a: str, b: str) -> None:
        if a != b and frozenset((a, b)) in self._cut:
            raise LinkDown(f"link {a}->{b} is down")

    def gossip_membership(self, node_id: str, lease_until: float,
                          weight: float, state: str) -> None:
        for peer in self.boxes.values():
            if peer.node_id == node_id:
                continue
            try:
                self._check_link(node_id, peer.node_id)
            except LinkDown:
                continue
            peer._record_member(node_id, lease_until, weight, state)

    def bootstrap(self) -> None:
        """All boxes heartbeat; recorded owners initialise at epoch 1."""
        for box in self.boxes.values():
            box.heartbeat()
        for box in self.boxes.values():
            for shard in range(self.shard_count):
                ranked = box.ranking(shard)
                if ranked:
                    state = box._state(shard)
                    if not state["owner"]:
                        role = ("owner" if ranked[0] == box.node_id
                                else "replica" if len(ranked) > 1
                                and ranked[1] == box.node_id else "")
                        box._set_state(shard, epoch=1, owner=ranked[0],
                                       applied_seq=0, role=role)

    def deliver(self, src: str, dst: str, env: Envelope) -> Receipt:
        self._check_link(src, dst)
        box = self.boxes.get(dst)
        if box is None:
            raise LinkDown(f"node {dst} not in cluster")
        return box.accept(env)

    def deliver_replica(self, src: str, dst: str, env: Envelope,
                        seq: int, epoch: int = 0) -> bool:
        self._check_link(src, dst)
        box = self.boxes.get(dst)
        if box is None:
            raise LinkDown(f"node {dst} not in cluster")
        return box.receive_replica(env, seq, epoch)

    def submit(self, via: str, key: str,
               payload: dict[str, Any] | None = None,
               **kwargs: Any) -> Receipt:
        return self.boxes[via].submit(key, payload, **kwargs)

    def submit_many(self, via: str,
                    items: list[dict[str, Any]], *,
                    workers: int | None = None) -> list[Receipt]:
        """Parallel by shard group; per-shard FIFO; owner first.

        Different shards never queue behind each other; items for
        one shard keep input order (owner seq = submission order).
        """
        box = self.boxes[via]
        groups: dict[int, list[tuple[int, dict[str, Any]]]] = {}
        for i, item in enumerate(items):
            shard = shard_for_key(str(item["key"]), self.shard_count)
            groups.setdefault(shard, []).append((i, item))
        ordered = sorted(
            groups.values(),
            key=lambda g: (0 if any(it.get("owner_priority")
                                    for _i, it in g) else 1,
                           g[0][0]))
        width = workers or shard_sizing()["workers"]
        results: list[Receipt | None] = [None] * len(items)

        def run_group(group: list[tuple[int, dict[str, Any]]]) -> None:
            for i, item in group:
                results[i] = box.submit(
                    str(item["key"]), item.get("payload") or {},
                    msg_id=item.get("msg_id"),
                    owner_priority=bool(item.get("owner_priority")),
                    force_owner=str(item.get("force_owner") or ""),
                    _learn=False)

        if width <= 1 or len(ordered) <= 1:
            for group in ordered:
                run_group(group)
        else:
            with ThreadPoolExecutor(
                    max_workers=min(width, len(ordered)),
                    # Per-shard FIFO apply: local store + replication
                    # waits, closure-bound; honest unknown.
                    work_kind="unknown") as pool:
                list(pool.map(run_group, ordered))
        done = [r for r in results if r is not None]
        applied = sum(1 for r in done
                      if r.state in ("applied", "duplicate"))
        # One batch outcome, true label: all applied = success,
        # any queued = denied access-path, else failure.
        record_shard_outcome(
            "shard_submit_many", applied == len(done),
            detail=f"{applied}/{len(done)} applied",
            status=(None if applied == len(done) else
                    "denied" if any(r.state == "queued" for r in done)
                    else "errored"))
        return done

    def rebalance(self, *, force: dict[int, str] | None = None
                  ) -> dict[str, Any]:
        """Move shards whose desired owner changed, with handoff.

        Reachable old owner → snapshot handoff at epoch+1 + fencing.
        Dead/unreachable old owner → replica promotion (honest
        ``data_gap`` when no shadow copy exists).
        """
        force = force or {}
        # Refresh views from reachable peers first.
        for box in self.boxes.values():
            if any(m["node_id"] == box.node_id and m["ready"]
                   for m in box.membership()):
                box.heartbeat()
        moves: list[dict[str, Any]] = []
        # Current recorded owner per shard: highest epoch wins.
        current: dict[int, tuple[int, str]] = {}
        for box in self.boxes.values():
            for shard in range(self.shard_count):
                state = box._state(shard)
                if state["owner"] and (
                        shard not in current
                        or int(state["epoch"]) > current[shard][0]):
                    current[shard] = (int(state["epoch"]),
                                      state["owner"])
        reference = next(iter(self.boxes.values()))
        for shard in range(self.shard_count):
            ranked = reference.ranking(shard)
            desired = force.get(shard) or (ranked[0] if ranked else "")
            if not desired:
                continue
            epoch, owner = current.get(shard, (1, ""))
            if owner == desired:
                continue
            if not owner and shard not in force:
                # Never written: HRW owner is de facto owner; do
                # not churn epochs promoting fresh shards.
                continue
            new_box = self.boxes.get(desired)
            if new_box is None:
                continue
            old_box = self.boxes.get(owner)
            old_ready = bool(old_box) and any(
                m["node_id"] == owner and m["ready"]
                for m in reference.membership())
            moved = None
            if old_box is not None and old_ready:
                try:
                    self._check_link(owner, desired)
                    snap = old_box.snapshot(shard)
                    moved = new_box.install_handoff(snap)
                    old_box.mark_handed_off(shard, moved["epoch"],
                                            desired)
                    moved["via"] = "handoff"
                except LinkDown:
                    moved = None
            if moved is None:
                moved = new_box.promote_from_replica(
                    shard, known_epoch=epoch)
                moved["via"] = "replica_promotion"
            moved.update({"shard": shard, "from": owner,
                          "to": desired})
            moves.append(moved)
        record_shard_outcome("shard_rebalance", True,
                             detail=f"{len(moves)} shards moved")
        return {"moved": moves, "moved_count": len(moves),
                "shards": self.shard_count}

    def ownership(self) -> list[dict[str, Any]]:
        reference = next(iter(self.boxes.values()))
        return reference.ownership()

    def metrics(self) -> dict[str, Any]:
        return {"boxes": {node: box.metrics()
                          for node, box in self.boxes.items()},
                "shards": self.shard_count,
                "cut_links": [sorted(c) for c in self._cut]}

    def close(self) -> None:
        for box in self.boxes.values():
            box.close()


class LoopbackLink:
    """Real 127.0.0.1 socket transport for one box (proof form).

    Length-prefixed JSON envelope in, receipt JSON out — the same
    wire shape a cross-machine transport carries, exercised over an
    actual loopback socket with no external network.
    """

    def __init__(self, box: ShardBox) -> None:
        self.box = box
        self._srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._srv.bind(("127.0.0.1", 0))
        self._srv.listen(8)
        self.port = int(self._srv.getsockname()[1])
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve,
                                        daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        self._srv.settimeout(0.2)
        while not self._stop.is_set():
            try:
                conn, _addr = self._srv.accept()
            except (TimeoutError, OSError):
                continue
            with conn:
                try:
                    header = conn.recv(4)
                    if len(header) < 4:
                        continue
                    length = int.from_bytes(header, "big")
                    body = b""
                    while len(body) < length:
                        chunk = conn.recv(length - len(body))
                        if not chunk:
                            break
                        body += chunk
                    env = Envelope.from_dict(json.loads(body))
                    receipt = self.box.accept(env)
                    out = json.dumps(receipt.to_dict()).encode()
                except Exception as exc:  # noqa: BLE001 - wire error
                    out = json.dumps(
                        {"state": "failed",
                         "detail": f"{type(exc).__name__}: {exc}"}
                    ).encode()
                conn.sendall(len(out).to_bytes(4, "big") + out)

    def send(self, env: Envelope, timeout: float = 5.0) -> dict[str, Any]:
        body = json.dumps(env.to_dict()).encode()
        with socket.create_connection(("127.0.0.1", self.port),
                                      timeout=timeout) as conn:
            conn.sendall(len(body).to_bytes(4, "big") + body)
            header = conn.recv(4)
            length = int.from_bytes(header, "big")
            data = b""
            while len(data) < length:
                data += conn.recv(length - len(data))
        return json.loads(data)

    def close(self) -> None:
        self._stop.set()
        try:
            self._srv.close()
        except OSError:
            pass
        self._thread.join(timeout=2)


def _demo_cluster(shards: int = 32) -> ShardCluster:
    boxes = [ShardBox(f"box-{i}", shard_count=shards)
             for i in range(3)]
    cluster = ShardCluster(boxes, shard_count=shards)
    cluster.bootstrap()
    return cluster


def demo() -> dict[str, Any]:
    cluster = _demo_cluster()
    try:
        receipts = cluster.submit_many("box-0", [
            {"key": f"chat:{i}", "payload": {"n": i}}
            for i in range(30)])
        owners = {r.owner for r in receipts}
        return {"submitted": len(receipts),
                "applied": sum(1 for r in receipts
                               if r.state == "applied"),
                "replica_acked": sum(1 for r in receipts
                                     if r.replica_acked),
                "owners_used": sorted(owners),
                "metrics": cluster.metrics()}
    finally:
        cluster.close()


def qa_self_check() -> dict[str, Any]:
    """Full execution proof: forward, dedupe, replication, partition
    outbox, rebalance handoff + fencing, dead-owner promotion,
    loopback socket.  In-process + 127.0.0.1 only."""
    started = time.perf_counter()
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "ok": bool(ok),
                       "detail": detail})

    now = [1000.0]
    boxes = [ShardBox(f"box-{i}", shard_count=32, lease_seconds=30,
                      clock=lambda: now[0]) for i in range(3)]
    cluster = ShardCluster(boxes, shard_count=32)
    try:
        cluster.bootstrap()
        receipts = cluster.submit_many("box-0", [
            {"key": f"group:{i}", "payload": {"n": i}}
            for i in range(60)])
        check("forward-to-owner applied",
              all(r.state == "applied" for r in receipts))
        check("multiple owners execute",
              len({r.owner for r in receipts}) >= 2,
              str(sorted({r.owner for r in receipts})))
        check("replica acked", all(r.replica_acked for r in receipts))
        # exactly-once dedupe
        again = cluster.submit("box-1", "group:0", {"n": 0},
                               msg_id=receipts[0].msg_id)
        check("dedupe exactly-once", again.state == "duplicate"
              and again.duplicate)
        # partition: cut origin->owner for a fresh key, queue, heal
        key = "group:partition"
        shard = shard_for_key(key, 32)
        owner = boxes[0].owner_of(shard)
        origin = next(b for b in boxes if b.node_id != owner)
        cluster.cut(origin.node_id, owner)
        queued = origin.submit(key, {"n": 99}, msg_id="partition-1")
        check("partition queues in outbox", queued.state == "queued"
              and origin.pending_outbox() >= 1)
        cluster.heal()
        retried = origin.retry_outbox()
        check("heal + retry applies once",
              any(r.state in ("applied", "duplicate")
                  for r in retried))
        # join a 4th box -> rebalance handoff moves some shards
        before = {o["shard"]: o["owner"] for o in cluster.ownership()}
        box3 = ShardBox("box-3", shard_count=32, lease_seconds=30,
                        clock=lambda: now[0])
        cluster.add(box3)
        result = cluster.rebalance()
        after = {o["shard"]: o["owner"] for o in cluster.ownership()}
        check("rebalance handoff moves shards to new box",
              result["moved_count"] > 0
              and any(o == "box-3" for o in after.values()),
              f"moved={result['moved_count']}")
        check("handoff via snapshot (reachable owners)",
              all(m["via"] == "handoff" for m in result["moved"]))
        # stale epoch fencing on a moved shard
        moved_shard = result["moved"][0]["shard"]
        old_owner = result["moved"][0]["from"]
        stale = Envelope(msg_id="stale-1", key="group:stale",
                         payload={}, origin=old_owner,
                         shard=moved_shard, epoch=1)
        try:
            cluster.boxes[result["moved"][0]["to"]].accept(stale)
            fenced = False
        except StaleEpoch:
            fenced = True
        check("stale epoch fenced", fenced)
        # data survived handoff: read a pre-move key from new owner
        survived = False
        for i in range(60):
            k = f"group:{i}"
            s = shard_for_key(k, 32)
            if before[s] != after[s]:
                got = cluster.boxes[after[s]].get(k)
                survived = bool(got and got["value"] == {"n": i})
                break
        check("handoff preserves data", survived)
        # dead owner: expire box-3 lease, rebalance promotes
        now[0] += 3600
        for box in boxes:
            box.heartbeat()
        result2 = cluster.rebalance()
        check("dead owner shards rehomed",
              all(o["owner"] != "box-3" for o in cluster.ownership()),
              f"moved={result2['moved_count']}")
        # loopback socket transport
        solo = ShardBox("solo", shard_count=8)
        solo.heartbeat(gossip=False)
        link = LoopbackLink(solo)
        try:
            env = Envelope(msg_id="loop-1", key="chat:loop",
                           payload={"via": "socket"}, origin="peer",
                           shard=shard_for_key("chat:loop", 8))
            wire = link.send(env)
            check("loopback socket forward applied",
                  wire.get("state") == "applied", str(wire))
        finally:
            link.close()
            solo.close()
    finally:
        cluster.close()
    ok = all(c["ok"] for c in checks)
    record_shard_outcome("shard_qa", ok,
                         latency_ms=(time.perf_counter() - started)
                         * 1000,
                         status=None if ok else "errored")
    return {"ok": ok, "checks": checks, "specialists": list(SPECIALISTS)}


def speed_proof(n: int = 600) -> dict[str, Any]:
    """Parallel shard submit vs serial, same work, same boxes."""
    items = [{"key": f"chat:{i % 120}", "payload": {"n": i}}
             for i in range(n)]
    # Real shard work per apply (handler latency): empty applies are
    # sqlite-lock-bound and parallelise poorly — reported as-is in
    # serial_per_s vs parallel_per_s with work, which is the shape
    # production handlers (context build, provider call) have.
    def _work(key: str, payload: dict[str, Any],
              meta: dict[str, Any]) -> None:
        time.sleep(0.002)
    boxes = [ShardBox(f"box-{i}", shard_count=64, handler=_work)
             for i in range(3)]
    cluster = ShardCluster(boxes, shard_count=64)
    cluster.bootstrap()
    try:
        t0 = time.perf_counter()
        serial = [cluster.submit("box-0", it["key"], it["payload"])
                  for it in items[:200]]
        serial_s = time.perf_counter() - t0
        t0 = time.perf_counter()
        parallel = cluster.submit_many("box-0", items)
        parallel_s = time.perf_counter() - t0
    finally:
        cluster.close()
    out = {"n_parallel": n, "n_serial": 200,
           "serial_200_s": round(serial_s, 3),
           "parallel_s": round(parallel_s, 3),
           "parallel_per_s": round(n / parallel_s) if parallel_s else 0,
           "serial_per_s": round(200 / serial_s) if serial_s else 0,
           "applied": sum(1 for r in parallel
                          if r.state == "applied"),
           "sizing": shard_sizing()}
    record_shard_outcome("shard_speed_proof",
                         out["applied"] == n,
                         latency_ms=parallel_s * 1000)
    return out


def health() -> dict[str, Any]:
    qa = qa_self_check()
    return {"ok": qa["ok"], "department": "mesh",
            "organ": "shard-forwarding",
            "checks_failed": [c["name"] for c in qa["checks"]
                              if not c["ok"]],
            "sizing": shard_sizing()}


def main(argv: list[str] | None = None) -> int:
    """``python -m nomorals.mesh.shard
    [health|qa|speed|demo|learning]``"""
    import sys
    args = list(sys.argv[1:] if argv is None else argv)
    verb = args[0] if args else "qa"
    verbs = {"health": health, "qa": qa_self_check,
             "speed": speed_proof, "demo": demo,
             "learning": learning_stats}
    if verb not in verbs:
        print("usage: python -m nomorals.mesh.shard "
              "[health|qa|speed|demo|learning]")
        return 2
    data = verbs[verb]()
    print(json.dumps(data, indent=2, default=str))
    return 0 if data.get("ok", True) is not False else 1


if __name__ == "__main__":
    raise SystemExit(main())
