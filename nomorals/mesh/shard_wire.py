"""Cross-machine shard wire transport through the hub endpoints.

Wave 9 built shard *execution* (``shard.py``: HRW ownership, lease
membership, forward-to-owner, exactly-once inbox, replica ack,
epoch-fenced handoff) with an in-process transport.  This module is
the real wire: every box serves its shard endpoints from its hub
(``nomorals.hub`` ``/mesh/shard/*`` routes) and every box forwards
through :class:`ShardWireTransport`, which implements the exact
cluster contract :class:`~nomorals.mesh.shard.ShardBox` already
speaks (``deliver`` / ``deliver_replica`` / ``gossip_membership``).
Nothing about execution semantics changes on the wire:

- **Lease fencing preserved** — membership gossip carries the lease
  deadline; an expired lease drops the node from ownership ranking
  on every box that heard it, and a write carrying a stale epoch is
  refused ``409 shard_stale_epoch`` by the owner, never applied.
- **Exactly once preserved** — the envelope ``msg_id`` is the
  idempotency key end to end.  The client retries network/5xx/429
  failures with the *same* ``msg_id``; the owner's durable inbox
  dedupes, so a retry after a lost ack returns ``duplicate`` with
  the original seq instead of applying twice.
- **Owner lane** — ``owner_priority`` envelopes execute on the
  hub's interactive lane with reserved workers background shard
  work may never occupy (``nomorals.core.lanes``); per-shard FIFO
  ordering is the lane key.  Replica/membership/state calls are
  served inline, never queued behind an accept that is waiting on
  a replica ack (that shape deadlocks two boxes replicating to
  each other).
- **Honest errors** — stale epoch → :class:`StaleEpoch` (409),
  auth → :class:`AuthError` (401/403, never retried), unreachable /
  5xx after retries → :class:`LinkDown` so the origin's durable
  outbox queues and ``retry_outbox`` heals it.  A handler failure
  at the owner is a ``failed`` receipt, not a transport error.
- **Fast, never design down** — keep-alive connection pool, parallel
  ``submit_many`` by shard group (owner groups first), width from
  the runtime sizing envelope / ``NM_MESH_SHARD_WORKERS``.  Shard
  count, replication and payload capability are identical on every
  profile; only scheduling width adapts.

Standalone: ``python -m nomorals.mesh.shard_wire health|qa|speed|demo``
runs three boxes wired through hub services with an in-process fake
sender — the full HTTP request/response shape, zero sockets.
"""
from __future__ import annotations

import http.client
import json
import os
import threading
import time
import urllib.parse
from typing import Any, Callable

from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor
from .errors import AuthError, MeshError, PayloadTooLarge
from .shard import (
    Envelope,
    LinkDown,
    Receipt,
    ShardBox,
    StaleEpoch,
    record_shard_outcome,
    shard_for_key,
    shard_sizing,
)

__all__ = [
    "WIRE_SCHEMA", "ROUTES", "SPECIALISTS", "TOOL_SPEC",
    "ShardWireError", "HubShardService", "ShardWireTransport",
    "fake_sender", "health", "qa_self_check", "speed_proof",
    "demo", "main",
]

WIRE_SCHEMA = "mesh-shard-wire/1"

ROUTES = (
    "POST /mesh/shard/accept",
    "POST /mesh/shard/replica",
    "POST /mesh/shard/membership",
    "POST /mesh/shard/handoff",
    "POST /mesh/shard/mark-handed-off",
    "POST /mesh/shard/promote",
    "GET /mesh/shard/state",
    "GET /mesh/shard/membership",
    "GET /mesh/shard/ownership",
    "GET /mesh/shard/get",
    "GET /mesh/shard/snapshot",
    "GET /mesh/shard/health",
)

SPECIALISTS = (
    {"name": "hub-shard-service", "unit": "shard_wire",
     "capabilities": ("shard_wire_server", "owner_lane",
                      "lease_fencing", "exactly_once"),
     "entrypoint": "nomorals.mesh.shard_wire.HubShardService",
     "description": "Hub /mesh/shard/* endpoints over one ShardBox: "
                    "accept on the owner lane, replica/membership/"
                    "handoff inline, honest status codes."},
    {"name": "shard-wire-transport", "unit": "shard_wire",
     "capabilities": ("shard_wire_client", "exactly_once",
                      "rebalance_handoff", "inbox_replication"),
     "entrypoint": "nomorals.mesh.shard_wire.ShardWireTransport",
     "description": "Cluster-contract client: forward/replicate/"
                    "gossip/rebalance to peer hubs, idempotent "
                    "retries, keep-alive pool."},
)

TOOL_SPEC = {
    "name": "mesh_shard_wire",
    "description": "Cross-machine shard transport via hub endpoints: "
                   "health/QA/speed/demo proof over the wire shape.",
    "actions": ["health", "qa", "speed", "demo"],
    "department": "mesh",
}

#: sender(method, url, body_dict, headers, timeout)
#:   -> (status, headers_dict, response_dict)
Sender = Callable[[str, str, dict[str, Any] | None,
                   dict[str, str], float],
                  tuple[int, dict[str, str], dict[str, Any]]]


class ShardWireError(MeshError):
    """A wire-level failure with its HTTP status + machine code."""

    code = "shard_wire_error"
    retryable = True

    def __init__(self, status: int, code: str, detail: str) -> None:
        super().__init__(detail)
        self.status = int(status)
        self.code = code
        self.detail = detail


def _receipt_from(data: dict[str, Any]) -> Receipt:
    return Receipt(
        msg_id=str(data.get("msg_id") or ""),
        shard=int(data.get("shard") or 0),
        owner=str(data.get("owner") or ""),
        state=str(data.get("state") or "failed"),
        seq=int(data.get("seq") or 0),
        epoch=int(data.get("epoch") or 0),
        replica=str(data.get("replica") or ""),
        replica_acked=bool(data.get("replica_acked")),
        duplicate=bool(data.get("duplicate")),
        detail=str(data.get("detail") or ""))


# ── server side: the hub shard endpoints over one box ────────────────

class HubShardService:
    """Serve ``/mesh/shard/*`` for one :class:`ShardBox`.

    ``handle(method, path, query, body) -> (status, dict)`` is the
    whole surface; the hub server owns auth/rate-limit/TLS and
    delegates here, and tests drive the same method through a fake
    sender.  Accept executes on the priority-lane executor
    (interactive lane + reserved workers for owner-priority,
    background lane otherwise, per-shard FIFO key); everything else
    is inline so replica acks never queue behind an accept.
    """

    def __init__(self, box: ShardBox, *, workers: int | None = None,
                 owner_reserve: int | None = None) -> None:
        self.box = box
        width = workers or shard_sizing()["workers"]
        reserve = (owner_reserve if owner_reserve is not None
                   else max(1, width // 4))
        from ..core.lanes import PriorityLaneExecutor
        self._lanes = PriorityLaneExecutor(
            workers=max(2, int(width)),
            interactive_reserve=max(1, int(reserve)),
            thread_name_prefix=f"nm-shard-{box.node_id}",
            # Accept = local apply + replica forwarding mix.
            work_kind="unknown")
        self._metrics = {"accepts": 0, "owner_lane": 0, "replicas": 0,
                         "membership": 0, "handoffs": 0,
                         "stale_rejected": 0, "bad_requests": 0}
        self._lock = threading.Lock()
        box.heartbeat(gossip=False)

    # -- helpers ------------------------------------------------------
    def _count(self, key: str) -> None:
        with self._lock:
            self._metrics[key] = self._metrics.get(key, 0) + 1

    def metrics(self) -> dict[str, Any]:
        with self._lock:
            counts = dict(self._metrics)
        return {"node_id": self.box.node_id, "schema": WIRE_SCHEMA,
                **counts, "box": self.box.metrics(),
                "lanes": {"workers": self._lanes.workers,
                          "owner_reserve":
                              self._lanes.interactive_reserve}}

    def close(self) -> None:
        try:
            self._lanes.shutdown(wait=False)
        except Exception:  # noqa: BLE001 - close is best-effort
            pass

    @staticmethod
    def _bad(detail: str) -> tuple[int, dict[str, Any]]:
        return 400, {"ok": False, "code": "bad_request",
                     "error": "bad_request", "detail": detail}

    # -- routing ------------------------------------------------------
    def handle(self, method: str, path: str,
               query: dict[str, list[str]] | None = None,
               body: dict[str, Any] | None = None
               ) -> tuple[int, dict[str, Any]]:
        query = query or {}
        body = body or {}
        box = self.box
        try:
            if method == "POST" and path == "/mesh/shard/accept":
                return self._accept(body)
            if method == "POST" and path == "/mesh/shard/replica":
                env = Envelope.from_dict(body.get("envelope") or {})
                ack = box.receive_replica(
                    env, int(body.get("seq") or 0),
                    epoch=int(body.get("epoch") or 0))
                self._count("replicas")
                return 200, {"ok": True, "ack": bool(ack),
                             "node_id": box.node_id}
            if method == "POST" and path == "/mesh/shard/membership":
                node_id = str(body.get("node_id") or "")
                if not node_id:
                    self._count("bad_requests")
                    return self._bad("node_id is required")
                box._record_member(
                    node_id, float(body.get("lease_until") or 0.0),
                    float(body.get("weight") or 1.0),
                    str(body.get("state") or "ready"))
                self._count("membership")
                return 200, {"ok": True, "node_id": box.node_id,
                             "membership": box.membership()}
            if method == "POST" and path == "/mesh/shard/handoff":
                snap = body.get("snapshot")
                if not isinstance(snap, dict) or "shard" not in snap:
                    self._count("bad_requests")
                    return self._bad("snapshot with shard is required")
                result = box.install_handoff(snap)
                self._count("handoffs")
                return 200, {"ok": True, **result}
            if method == "POST" and path == "/mesh/shard/mark-handed-off":
                box.mark_handed_off(int(body["shard"]),
                                    int(body.get("epoch") or 0),
                                    str(body.get("new_owner") or ""))
                return 200, {"ok": True, "node_id": box.node_id}
            if method == "POST" and path == "/mesh/shard/promote":
                result = box.promote_from_replica(
                    int(body["shard"]),
                    known_epoch=int(body.get("known_epoch") or 0))
                return 200, {"ok": True, **result}
            if method == "GET" and path == "/mesh/shard/state":
                return 200, {"ok": True, "node_id": box.node_id,
                             "schema": WIRE_SCHEMA,
                             "shard_count": box.shard_count,
                             "membership": box.membership(),
                             "ownership": box.ownership(),
                             "metrics": self.metrics()}
            if method == "GET" and path == "/mesh/shard/membership":
                return 200, {"ok": True, "node_id": box.node_id,
                             "membership": box.membership()}
            if method == "GET" and path == "/mesh/shard/ownership":
                return 200, {"ok": True, "node_id": box.node_id,
                             "ownership": box.ownership()}
            if method == "GET" and path == "/mesh/shard/get":
                key = (query.get("key") or [""])[0]
                if not key:
                    self._count("bad_requests")
                    return self._bad("key is required")
                return 200, {"ok": True, "node_id": box.node_id,
                             "value": box.get(key)}
            if method == "GET" and path == "/mesh/shard/snapshot":
                shard = int((query.get("shard") or ["-1"])[0])
                if shard < 0 or shard >= box.shard_count:
                    self._count("bad_requests")
                    return self._bad(f"shard {shard} out of range")
                return 200, {"ok": True, "node_id": box.node_id,
                             "snapshot": box.snapshot(shard)}
            if method == "GET" and path == "/mesh/shard/health":
                return 200, {"ok": True, "node_id": box.node_id,
                             "schema": WIRE_SCHEMA,
                             "membership": box.membership(),
                             "pending_outbox": box.pending_outbox()}
        except StaleEpoch as exc:
            self._count("stale_rejected")
            return 409, {"ok": False, "code": StaleEpoch.code,
                         "error": StaleEpoch.code, "detail": str(exc),
                         "node_id": box.node_id}
        except PayloadTooLarge as exc:
            return 413, {"ok": False, "code": "payload_too_large",
                         "error": "payload_too_large",
                         "detail": str(exc), "node_id": box.node_id}
        except (KeyError, TypeError, ValueError) as exc:
            self._count("bad_requests")
            return self._bad(f"{type(exc).__name__}: {exc}")
        return 404, {"ok": False, "code": "not_found",
                     "error": "not_found",
                     "detail": f"no route {method} {path}"}

    def _accept(self, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        env = Envelope.from_dict(body.get("envelope") or body)
        from ..core.lanes import BACKGROUND, INTERACTIVE
        priority = INTERACTIVE if env.owner_priority else BACKGROUND
        self._count("accepts")
        if env.owner_priority:
            self._count("owner_lane")
        future = self._lanes.submit(
            self.box.accept, env, priority=priority,
            key=f"shard:{env.shard}")
        receipt = future.result()
        return 200, {"ok": receipt.state != "failed",
                     "node_id": self.box.node_id,
                     "receipt": receipt.to_dict()}


# ── client side: cluster contract over HTTP ──────────────────────────

class _HttpSender:
    """Keep-alive stdlib sender (checkout pool, per host)."""

    def __init__(self, max_per_host: int = 16) -> None:
        self._idle: dict[tuple[str, str, int],
                         list[http.client.HTTPConnection]] = {}
        self._max = max(1, int(max_per_host))
        self._lock = threading.Lock()

    def __call__(self, method: str, url: str,
                 body: dict[str, Any] | None,
                 headers: dict[str, str], timeout: float
                 ) -> tuple[int, dict[str, str], dict[str, Any]]:
        parsed = urllib.parse.urlparse(url)
        scheme = parsed.scheme or "http"
        host = parsed.hostname or ""
        port = parsed.port or (443 if scheme == "https" else 80)
        path = parsed.path or "/"
        if parsed.query:
            path += "?" + parsed.query
        key = (scheme, host, port)
        conn = None
        with self._lock:
            idle = self._idle.get(key) or []
            if idle:
                conn = idle.pop()
        if conn is None:
            cls = (http.client.HTTPSConnection if scheme == "https"
                   else http.client.HTTPConnection)
            conn = cls(host, port, timeout=timeout)
        else:
            conn.timeout = timeout
        payload = (json.dumps(body).encode("utf-8")
                   if body is not None else None)
        try:
            conn.request(method, path, body=payload, headers=headers)
            resp = conn.getresponse()
            raw = resp.read()
            status = int(resp.status)
            resp_headers = {k: v for k, v in resp.getheaders()}
        except Exception:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass
            raise
        if resp.will_close:
            conn.close()
        else:
            with self._lock:
                idle = self._idle.setdefault(key, [])
                if len(idle) < self._max:
                    idle.append(conn)
                else:
                    conn.close()
        try:
            data = json.loads(raw.decode("utf-8")) if raw else {}
        except (ValueError, UnicodeDecodeError):
            data = {"ok": False, "code": "bad_response",
                    "detail": raw[:200].decode("utf-8", "replace")}
        if not isinstance(data, dict):
            data = {"ok": False, "code": "bad_response",
                    "detail": "response was not a JSON object"}
        return status, resp_headers, data


def fake_sender(services: dict[str, HubShardService],
                *, cut: set[frozenset] | None = None) -> Sender:
    """In-process sender routing ``http://<node>/mesh/shard/*`` to
    hub services — the full wire shape with zero sockets (tests,
    standalone proof).  ``cut`` holds frozenset({src, dst}) pairs
    whose link is down; the src rides the ``X-NM-Node`` header.
    """
    cut = cut if cut is not None else set()

    def send(method: str, url: str, body: dict[str, Any] | None,
             headers: dict[str, str], timeout: float
             ) -> tuple[int, dict[str, str], dict[str, Any]]:
        parsed = urllib.parse.urlparse(url)
        dst = parsed.hostname or ""
        src = headers.get("X-NM-Node", "")
        if src and dst and frozenset((src, dst)) in cut:
            raise ConnectionError(f"link {src}->{dst} is down")
        service = services.get(dst)
        if service is None:
            raise ConnectionError(f"no hub service for node {dst!r}")
        # Round-trip through JSON: the fake must not pass objects a
        # real wire could not carry.
        wire_body = (json.loads(json.dumps(body))
                     if body is not None else {})
        query = urllib.parse.parse_qs(parsed.query)
        status, data = service.handle(method, parsed.path, query,
                                      wire_body)
        return status, {}, json.loads(json.dumps(data, default=str))

    return send


class ShardWireTransport:
    """The cluster contract over hub HTTP endpoints.

    ``peers`` maps node_id → hub base URL (``http://host:8861``).
    Attach to a local box with :meth:`attach`; the box then forwards,
    replicates and gossips exactly as it did in-process.  Retries
    are idempotent (same ``msg_id``), auth failures are never
    retried, and unreachable owners raise :class:`LinkDown` so the
    durable outbox takes over — honest queueing, never a fake ack.
    """

    def __init__(self, peers: dict[str, str], *, token: str = "",
                 timeout: float = 15.0, retries: int = 2,
                 sender: Sender | None = None,
                 backoff_base: float = 0.05) -> None:
        self.peers = {str(k): str(v).rstrip("/")
                      for k, v in peers.items()}
        self.token = token or os.environ.get("NM_HUB_TOKEN") or ""
        self.timeout = float(timeout)
        self.retries = max(0, int(retries))
        self.backoff_base = float(backoff_base)
        self._sender: Sender = sender or _HttpSender()
        self.local: ShardBox | None = None
        self._metrics = {"calls": 0, "retries": 0, "link_down": 0,
                         "stale": 0, "auth_failed": 0}
        self._lock = threading.Lock()

    # -- wiring -------------------------------------------------------
    def attach(self, box: ShardBox) -> ShardBox:
        """Make this transport the box's cluster (forward/replicate/
        gossip go over the wire; the box keeps its durable store)."""
        self.local = box
        box.cluster = self  # type: ignore[assignment]
        self.peers.setdefault(box.node_id, f"http://{box.node_id}")
        box.heartbeat()
        return box

    def metrics(self) -> dict[str, Any]:
        with self._lock:
            return {"peers": dict(self.peers), **self._metrics}

    def _count(self, key: str) -> None:
        with self._lock:
            self._metrics[key] = self._metrics.get(key, 0) + 1

    # -- one call, honest error mapping -------------------------------
    def _call(self, dst: str, method: str, path: str,
              body: dict[str, Any] | None = None, *,
              owner_priority: bool = False) -> dict[str, Any]:
        base = self.peers.get(dst)
        if not base:
            self._count("link_down")
            raise LinkDown(f"no hub URL known for node {dst!r}")
        headers = {"Content-Type": "application/json",
                   "X-NM-Shard-Wire": WIRE_SCHEMA}
        if self.local is not None:
            headers["X-NM-Node"] = self.local.node_id
        if owner_priority:
            headers["X-NM-Owner-Priority"] = "1"
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        url = base + path
        last_error = ""
        for attempt in range(self.retries + 1):
            if attempt:
                self._count("retries")
                time.sleep(self.backoff_base * (2 ** (attempt - 1)))
            self._count("calls")
            try:
                status, _resp_headers, data = self._sender(
                    method, url, body, headers, self.timeout)
            except Exception as exc:  # noqa: BLE001 - wire failure
                last_error = f"{type(exc).__name__}: {exc}"
                continue
            if status in (401, 403):
                self._count("auth_failed")
                raise AuthError(
                    f"hub for {dst} rejected credentials "
                    f"({status}): {data.get('detail') or data}")
            if status == 409 and data.get("code") == StaleEpoch.code:
                self._count("stale")
                raise StaleEpoch(str(data.get("detail") or
                                     "stale epoch"))
            if status == 413:
                raise PayloadTooLarge(
                    str(data.get("detail") or "payload too large"))
            if status >= 500 or status == 429:
                last_error = (f"hub {dst} HTTP {status}: "
                              f"{data.get('detail') or data}")
                continue
            if status >= 400:
                raise ShardWireError(
                    status, str(data.get("code") or "bad_request"),
                    str(data.get("detail") or data))
            return data
        self._count("link_down")
        raise LinkDown(f"hub for {dst} unreachable: {last_error}")

    # -- cluster contract (what ShardBox calls) -----------------------
    def deliver(self, src: str, dst: str, env: Envelope) -> Receipt:
        if self.local is not None and dst == self.local.node_id:
            return self.local.accept(env)
        data = self._call(
            dst, "POST", "/mesh/shard/accept",
            {"envelope": env.to_dict()},
            owner_priority=env.owner_priority)
        receipt = data.get("receipt")
        if not isinstance(receipt, dict):
            raise LinkDown(f"hub for {dst} returned no receipt")
        return _receipt_from(receipt)

    def deliver_replica(self, src: str, dst: str, env: Envelope,
                        seq: int, epoch: int = 0) -> bool:
        if self.local is not None and dst == self.local.node_id:
            return self.local.receive_replica(env, seq, epoch)
        data = self._call(
            dst, "POST", "/mesh/shard/replica",
            {"envelope": env.to_dict(), "seq": seq, "epoch": epoch},
            owner_priority=env.owner_priority)
        return bool(data.get("ack"))

    def gossip_membership(self, node_id: str, lease_until: float,
                          weight: float, state: str) -> None:
        body = {"node_id": node_id, "lease_until": lease_until,
                "weight": weight, "state": state}
        for dst in list(self.peers):
            if dst == node_id:
                continue
            try:
                data = self._call(dst, "POST",
                                  "/mesh/shard/membership", body)
            except MeshError:
                continue  # gossip is best-effort; lease expiry fences
            # Learn the peer's view back (and the peer itself) so a
            # fresh box converges without a coordinator.
            if self.local is not None:
                for member in data.get("membership") or []:
                    if member.get("node_id") != self.local.node_id:
                        self.local._record_member(
                            str(member["node_id"]),
                            float(member.get("lease_until") or 0.0),
                            float(member.get("weight") or 1.0),
                            "ready" if member.get("ready") else "gone")

    # -- reads / rebalance over the wire ------------------------------
    def state(self, dst: str) -> dict[str, Any]:
        if self.local is not None and dst == self.local.node_id:
            box = self.local
            return {"ok": True, "node_id": dst,
                    "shard_count": box.shard_count,
                    "membership": box.membership(),
                    "ownership": box.ownership()}
        return self._call(dst, "GET", "/mesh/shard/state")

    def get(self, dst: str, key: str) -> dict[str, Any] | None:
        if self.local is not None and dst == self.local.node_id:
            return self.local.get(key)
        data = self._call(
            dst, "GET",
            "/mesh/shard/get?key=" + urllib.parse.quote(str(key)))
        value = data.get("value")
        return value if isinstance(value, dict) else None

    def _snapshot(self, dst: str, shard: int) -> dict[str, Any]:
        if self.local is not None and dst == self.local.node_id:
            return self.local.snapshot(shard)
        data = self._call(dst, "GET",
                          f"/mesh/shard/snapshot?shard={int(shard)}")
        snap = data.get("snapshot")
        if not isinstance(snap, dict):
            raise LinkDown(f"hub for {dst} returned no snapshot")
        return snap

    def _install(self, dst: str, snap: dict[str, Any]) -> dict[str, Any]:
        if self.local is not None and dst == self.local.node_id:
            return self.local.install_handoff(snap)
        return self._call(dst, "POST", "/mesh/shard/handoff",
                          {"snapshot": snap})

    def _mark_handed_off(self, dst: str, shard: int, epoch: int,
                         new_owner: str) -> None:
        if self.local is not None and dst == self.local.node_id:
            self.local.mark_handed_off(shard, epoch, new_owner)
            return
        self._call(dst, "POST", "/mesh/shard/mark-handed-off",
                   {"shard": shard, "epoch": epoch,
                    "new_owner": new_owner})

    def _promote(self, dst: str, shard: int,
                 known_epoch: int) -> dict[str, Any]:
        if self.local is not None and dst == self.local.node_id:
            return self.local.promote_from_replica(
                shard, known_epoch=known_epoch)
        return self._call(dst, "POST", "/mesh/shard/promote",
                          {"shard": shard,
                           "known_epoch": known_epoch})

    def submit_many(self, items: list[dict[str, Any]], *,
                    workers: int | None = None) -> list[Receipt]:
        """Parallel by shard group from the local box; per-shard
        FIFO; owner-priority groups schedule first."""
        if self.local is None:
            raise LinkDown("transport is not attached to a local box")
        box = self.local
        groups: dict[int, list[tuple[int, dict[str, Any]]]] = {}
        for i, item in enumerate(items):
            shard = shard_for_key(str(item["key"]), box.shard_count)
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
                    work_kind="unknown") as pool:
                list(pool.map(run_group, ordered))
        done = [r for r in results if r is not None]
        applied = sum(1 for r in done
                      if r.state in ("applied", "duplicate"))
        record_shard_outcome(
            "shard_wire_submit_many", applied == len(done),
            detail=f"{applied}/{len(done)} applied over wire",
            status=(None if applied == len(done) else
                    "denied" if any(r.state == "queued" for r in done)
                    else "errored"))
        return done

    def rebalance(self, *, force: dict[int, str] | None = None
                  ) -> dict[str, Any]:
        """Cross-machine rebalance: snapshot handoff at epoch+1 over
        the wire, former-owner fencing, replica promotion with an
        honest ``data_gap`` when the old owner is unreachable."""
        if self.local is None:
            raise LinkDown("transport is not attached to a local box")
        force = force or {}
        reference = self.local
        reference.heartbeat()
        # Current recorded owner per shard: highest epoch wins,
        # gathered from every reachable peer's state endpoint.
        current: dict[int, tuple[int, str]] = {}
        reachable: set[str] = set()
        for node in list(self.peers):
            try:
                state = self.state(node)
            except MeshError:
                continue
            reachable.add(node)
            for row in state.get("ownership") or []:
                shard = int(row["shard"])
                owner = str(row.get("recorded_owner") or "")
                epoch = int(row.get("epoch") or 1)
                if owner and (shard not in current
                              or epoch > current[shard][0]):
                    current[shard] = (epoch, owner)
        moves: list[dict[str, Any]] = []
        for shard in range(reference.shard_count):
            ranked = reference.ranking(shard)
            desired = force.get(shard) or (ranked[0] if ranked else "")
            if not desired or desired not in reachable:
                continue
            epoch, owner = current.get(shard, (1, ""))
            if owner == desired:
                continue
            if not owner and shard not in force:
                # Never written (no recorded owner anywhere): the
                # HRW owner is already the de facto owner and will
                # record itself on first apply.  Promoting every
                # fresh shard would churn epochs for nothing.
                continue
            moved = None
            if owner and owner in reachable:
                try:
                    snap = self._snapshot(owner, shard)
                    moved = self._install(desired, snap)
                    self._mark_handed_off(
                        owner, shard, int(moved["epoch"]), desired)
                    moved["via"] = "handoff"
                except MeshError:
                    moved = None
            if moved is None:
                moved = self._promote(desired, shard, epoch)
                moved["via"] = "replica_promotion"
            moved.update({"shard": shard, "from": owner,
                          "to": desired})
            moves.append(moved)
        record_shard_outcome("shard_wire_rebalance", True,
                             detail=f"{len(moves)} shards moved "
                                    "over wire")
        return {"moved": moves, "moved_count": len(moves),
                "shards": reference.shard_count,
                "reachable": sorted(reachable)}


# ── standalone proof (fake sender, zero sockets) ─────────────────────

def _demo_wiring(shards: int = 32, clock: Any = None):
    boxes = {}
    services = {}
    for i in range(3):
        kwargs = {"clock": clock} if clock else {}
        box = ShardBox(f"box-{i}", shard_count=shards,
                       lease_seconds=30, **kwargs)
        boxes[box.node_id] = box
        services[box.node_id] = HubShardService(box, workers=4)
    cut: set[frozenset] = set()
    peers = {node: f"http://{node}" for node in boxes}
    transports = {}
    for node, box in boxes.items():
        transport = ShardWireTransport(
            peers, sender=fake_sender(services, cut=cut),
            retries=1, backoff_base=0.0)
        transport.attach(box)
        transports[node] = transport
    # Converge membership: every box heartbeats through the wire.
    for box in boxes.values():
        box.heartbeat()
    return boxes, services, transports, cut


def _close(boxes, services) -> None:
    for service in services.values():
        service.close()
    for box in boxes.values():
        box.close()


def demo() -> dict[str, Any]:
    boxes, services, transports, _cut = _demo_wiring()
    try:
        receipts = transports["box-0"].submit_many([
            {"key": f"chat:{i}", "payload": {"n": i}}
            for i in range(30)])
        return {"submitted": len(receipts),
                "applied": sum(1 for r in receipts
                               if r.state == "applied"),
                "replica_acked": sum(1 for r in receipts
                                     if r.replica_acked),
                "owners_used": sorted({r.owner for r in receipts}),
                "wire": transports["box-0"].metrics()}
    finally:
        _close(boxes, services)


def qa_self_check() -> dict[str, Any]:
    """Wire proof: forward, dedupe, replica, partition outbox +
    heal, stale-epoch fencing, handoff rebalance, owner lane."""
    started = time.perf_counter()
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "ok": bool(ok),
                       "detail": detail})

    boxes, services, transports, cut = _demo_wiring()
    try:
        receipts = transports["box-0"].submit_many([
            {"key": f"group:{i}", "payload": {"n": i}}
            for i in range(60)])
        check("wire forward-to-owner applied",
              all(r.state == "applied" for r in receipts))
        check("multiple owners execute over wire",
              len({r.owner for r in receipts}) >= 2,
              str(sorted({r.owner for r in receipts})))
        check("replica acked over wire",
              all(r.replica_acked for r in receipts))
        again = boxes["box-1"].submit("group:0", {"n": 0},
                                      msg_id=receipts[0].msg_id)
        check("exactly-once dedupe over wire",
              again.state == "duplicate" and again.duplicate
              and again.seq == receipts[0].seq)
        owner = receipts[0].owner
        got = transports["box-0"].get(owner, "group:0")
        check("wire get reads owner state",
              bool(got) and got["value"] == {"n": 0})
        # Partition: cut box-0 from every peer; a key owned
        # elsewhere queues in the durable outbox, then heals.
        remote_key = next(
            f"remote:{i}" for i in range(1000)
            if boxes["box-0"].owner_of(
                shard_for_key(f"remote:{i}", 32)) != "box-0")
        for peer in ("box-1", "box-2"):
            cut.add(frozenset(("box-0", peer)))
        queued = boxes["box-0"].submit(remote_key, {"n": 1},
                                       msg_id="wire-partition-1")
        check("partition queues honestly",
              queued.state == "queued"
              and boxes["box-0"].pending_outbox() >= 1,
              queued.detail)
        cut.clear()
        healed = boxes["box-0"].retry_outbox()
        check("outbox heals after partition",
              any(r.msg_id == "wire-partition-1"
                  and r.state in ("applied", "duplicate")
                  for r in healed))
        # Rebalance over the wire, then stale-epoch fencing.
        shard0 = receipts[0].shard
        old_owner = boxes["box-0"].owner_of(shard0)
        new_owner = next(n for n in boxes if n != old_owner)
        result = transports["box-0"].rebalance(
            force={shard0: new_owner})
        moved = [m for m in result["moved"] if m["shard"] == shard0]
        check("wire handoff rebalance",
              bool(moved) and moved[0]["via"] == "handoff"
              and moved[0]["to"] == new_owner, str(moved))
        stale = Envelope(msg_id="wire-stale-1", key="group:0",
                         payload={"n": 99}, origin="box-0",
                         shard=shard0, epoch=1,
                         force_owner=new_owner)
        try:
            transports["box-0"].deliver("box-0", new_owner, stale)
            check("stale epoch fenced over wire", False,
                  "stale write was accepted")
        except StaleEpoch:
            check("stale epoch fenced over wire", True)
        # Owner lane: owner-priority executes and is counted.
        prio = boxes["box-0"].submit("group:0", {"n": 2},
                                     owner_priority=True,
                                     force_owner=new_owner)
        check("owner-priority lane executes",
              prio.state == "applied"
              and services[new_owner].metrics()["owner_lane"] >= 1)
    finally:
        _close(boxes, services)
    ok_all = all(c["ok"] for c in checks)
    record_shard_outcome("shard_wire_qa", ok_all,
                         latency_ms=(time.perf_counter() - started)
                         * 1000,
                         status=None if ok_all else "errored")
    return {"ok": ok_all, "schema": WIRE_SCHEMA, "checks": checks,
            "routes": list(ROUTES)}


def speed_proof() -> dict[str, Any]:
    boxes, services, transports, _cut = _demo_wiring()
    try:
        items = [{"key": f"speed:{i}", "payload": {"n": i}}
                 for i in range(240)]
        started = time.perf_counter()
        receipts = transports["box-0"].submit_many(items)
        elapsed = time.perf_counter() - started
        applied = sum(1 for r in receipts if r.state == "applied")
        return {"ok": applied == len(items), "submitted": len(items),
                "applied": applied,
                "seconds": round(elapsed, 3),
                "per_second": round(len(items) / elapsed)
                if elapsed else None,
                "owners_used": sorted({r.owner for r in receipts}),
                "sizing": shard_sizing()}
    finally:
        _close(boxes, services)


def health() -> dict[str, Any]:
    qa = qa_self_check()
    return {"ok": qa["ok"], "schema": WIRE_SCHEMA,
            "checks_failed": [c["name"] for c in qa["checks"]
                              if not c["ok"]],
            "routes": list(ROUTES)}


def main(argv: list[str] | None = None) -> int:
    import sys
    args = list(sys.argv[1:] if argv is None else argv)
    verb = args[0] if args else "health"
    verbs = {"health": health, "qa": qa_self_check,
             "speed": speed_proof, "demo": demo}
    if verb not in verbs:
        print("usage: python -m nomorals.mesh.shard_wire "
              "[health|qa|speed|demo]")
        return 2
    data = verbs[verb]()
    print(json.dumps(data, indent=2, default=str))
    return 0 if data.get("ok", True) is not False else 1


if __name__ == "__main__":
    raise SystemExit(main())
