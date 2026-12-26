"""Production composition for multi-box shard forwarding.

Wave 9 built shard *execution* (:mod:`nomorals.mesh.shard`) and
wave 10 the cross-machine wire (:mod:`nomorals.mesh.shard_wire`,
hub ``/mesh/shard/*`` endpoints).  What was missing was the
composition root: nothing in production discovered peers, attached
a local box to the wire transport at boot, or exposed the shard
cluster to the owner.  This module is that root — one system, no
parallel truth:

- **Peer discovery** — precedence: explicit argument >
  ``NM_MESH_SHARD_PEERS`` (``node=url,node2=url2`` or JSON) >
  durable peer registry ``$NM_HOME/mesh_shard_peers.json``
  (atomic write, corrupt-file quarantine + recovery) >
  ``NM_HUB_URL`` as a candidate hub whose node id is learned by
  probing ``GET /mesh/shard/health``.  Owner override is
  unlimited: any number of peers, any URLs, re-registered at will
  (:func:`register_peer` / :func:`unregister_peer`).
- **Probe** — every peer is probed on parallel lanes (width from
  the runtime sizing envelope / ``NM_MESH_SHARD_WORKERS``;
  capability identical on every profile, only width adapts).
  A peer that does not answer, answers with a different node id,
  or rejects credentials is reported honestly in the attach
  report and recorded under its true learning label
  (``denied`` access path, never success, never incompetence);
  it never blocks boot and never starves the owner lane — the
  local box serves its own shards and the durable outbox queues
  forwards until :meth:`ShardComposition.retry_outbox` heals.
- **Boot attach** — :func:`attach_shard` composes box +
  :class:`~nomorals.mesh.shard_wire.ShardWireTransport` +
  discovery + probe + heartbeat gossip + outbox recovery, and
  the hub server calls it at ``start()`` when peers are
  configured, so ``nm mesh serve`` boots already attached.
- **Owner surface** — :class:`ShardComposition` submit /
  submit_many (parallel by shard group, per-shard FIFO,
  owner-priority groups first) / get / ownership / membership /
  rebalance / retry_outbox / status, ridden by
  ``nm mesh shard peers|status|attach|submit|get|ownership|
  membership|rebalance|retry-outbox``.
- **Learning** — attach/probe/submit outcomes record into the
  shared department-learning contract (department ``mesh``)
  under true labels, success AND failure, fail-open.
- **Standalone proof** — ``python -m nomorals.mesh.composition
  health|qa|speed|demo`` wires three boxes through hub services
  with an in-process fake sender: discovery, probe, attach,
  forward-to-owner, replica, outbox recovery after a cut link,
  zero sockets, zero credentials.

Truly free: no peer count cap, no payload gate beyond the shard
layer's own owner-tunable limit, no moral filtering of keys or
payloads.  ``NM_HUB_SHARD=0`` disables the hub endpoints (the
owner's switch); composition itself never refuses the owner.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import socket
import tempfile
import threading
import time
from ..core.farm_executor import FarmThreadPoolExecutor as ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Sequence

from .errors import MeshError
from .shard import (
    Receipt,
    ShardBox,
    record_shard_outcome,
    shard_for_key,
    shard_sizing,
)
from .shard_wire import ShardWireTransport

__all__ = [
    "COMPOSITION_SCHEMA",
    "PEERS_FILENAME",
    "SPECIALISTS",
    "TOOL_SPEC",
    "ShardComposition",
    "attach_shard",
    "compose_shard",
    "demo",
    "discover_peers",
    "health",
    "load_peer_registry",
    "main",
    "parse_peers",
    "peers_path",
    "persist_peers",
    "probe_peers",
    "qa_self_check",
    "register_peer",
    "shard_status",
    "speed_proof",
    "unregister_peer",
]

COMPOSITION_SCHEMA = "mesh-shard-composition/1"
PEERS_FILENAME = "mesh_shard_peers.json"
_log = logging.getLogger(__name__)

SPECIALISTS = (
    {"name": "peer-discovery", "unit": "composition",
     "capabilities": ("peer_discovery", "peer_registry",
                      "owner_override"),
     "entrypoint": "nomorals.mesh.composition.discover_peers",
     "description": "Explicit > NM_MESH_SHARD_PEERS > durable "
                    "registry > NM_HUB_URL candidate discovery."},
    {"name": "peer-probe", "unit": "composition",
     "capabilities": ("parallel_probe", "honest_health",
                      "true_label_learning"),
     "entrypoint": "nomorals.mesh.composition.probe_peers",
     "description": "Parallel-lane /mesh/shard/health probe; "
                    "unreachable/mismatched/auth peers reported, "
                    "never boot-blocking."},
    {"name": "boot-attach", "unit": "composition",
     "capabilities": ("boot_attach", "heartbeat_gossip",
                      "outbox_recovery"),
     "entrypoint": "nomorals.mesh.composition.attach_shard",
     "description": "Box + wire transport + discovery + probe "
                    "+ gossip + outbox heal, composed at hub "
                    "start and by nm mesh shard attach."},
    {"name": "shard-owner-surface", "unit": "composition",
     "capabilities": ("submit", "submit_many", "get",
                      "ownership", "rebalance"),
     "entrypoint": "nomorals.mesh.composition.ShardComposition",
     "description": "Owner submit/get/ownership/membership/"
                    "rebalance/retry-outbox over the wire."},
)

TOOL_SPEC = {
    "name": "mesh_shard_composition",
    "description": "Shard peer discovery, probe, boot attach and "
                   "owner submit/get/ownership/rebalance over "
                   "the hub shard wire.",
    "actions": ["peers", "status", "attach", "submit", "get",
                "ownership", "membership", "rebalance",
                "retry_outbox", "health", "qa", "speed", "demo"],
    "department": "mesh",
}


# ---------------------------------------------------------------------------
# Peer discovery: explicit > env > durable registry > hub candidate
# ---------------------------------------------------------------------------

def _home(home: str | Path | None = None,
          environ: Mapping[str, str] | None = None) -> Path:
    env = os.environ if environ is None else environ
    raw = str(home or "").strip() or str(
        env.get("NM_HOME") or "").strip() or "~/.nomorals"
    return Path(raw).expanduser()


def peers_path(home: str | Path | None = None,
               environ: Mapping[str, str] | None = None) -> Path:
    """Durable peer registry path under ``$NM_HOME``."""
    return _home(home, environ) / PEERS_FILENAME


def parse_peers(raw: Any) -> dict[str, str]:
    """Parse a peer spec into ``{node_id: hub_base_url}``.

    Accepts a mapping, a JSON object string, a JSON list of
    ``{"node_id", "url"}`` objects, or ``node=url`` pairs separated
    by commas/semicolons/whitespace.  Raises :class:`ValueError`
    with the offending fragment — discovery never guesses.
    """
    if raw is None or raw == "":
        return {}
    if isinstance(raw, Mapping):
        if any(not isinstance(k, str) or not isinstance(v, str)
               for k, v in raw.items()):
            raise ValueError("peer spec must map strings to strings")
        items = list(raw.items())
    elif isinstance(raw, (list, tuple)):
        items = []
        for entry in raw:
            if isinstance(entry, Mapping):
                items.append((str(entry.get("node_id") or ""),
                              str(entry.get("url") or "")))
            else:
                items.extend(parse_peers(str(entry)).items())
    elif isinstance(raw, str):
        text = raw.strip()
        if not text:
            return {}
        if text[0] in "[{":
            try:
                return parse_peers(json.loads(text))
            except json.JSONDecodeError as exc:
                raise ValueError(
                    f"invalid JSON peer spec: {exc}") from exc
        items = []
        for fragment in text.replace(";", ",").replace("\n", ",") \
                .split(","):
            fragment = fragment.strip()
            if not fragment:
                continue
            node, sep, url = fragment.partition("=")
            if not sep or not node.strip() or not url.strip():
                raise ValueError(
                    f"invalid peer fragment {fragment!r} "
                    "(expected node=url)")
            items.append((node.strip(), url.strip()))
    else:
        raise ValueError(f"unsupported peer spec type: "
                         f"{type(raw).__name__}")
    peers: dict[str, str] = {}
    for node, url in items:
        node, url = node.strip(), url.strip().rstrip("/")
        if not node or not url:
            raise ValueError(f"peer needs node and url: {node!r}={url!r}")
        if "://" not in url:
            url = "http://" + url
        peers[node] = url
    return peers


def load_peer_registry(home: str | Path | None = None,
                       environ: Mapping[str, str] | None = None,
                       ) -> dict[str, Any]:
    """Load the durable peer registry; corrupt state is quarantined.

    Recovery posture: a registry that does not parse is renamed
    ``.corrupt-<ts>`` beside itself (never silently dropped, never
    boot-blocking) and discovery proceeds with no registry peers.
    """
    path = peers_path(home, environ)
    if not path.is_file():
        return {"peers": {}, "path": str(path), "present": False,
                "recovery": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        peers = parse_peers(data.get("peers", data)
                            if isinstance(data, dict) else data)
        return {"peers": peers, "path": str(path), "present": True,
                "recovery": []}
    except Exception as exc:  # noqa: BLE001 - recovery, not a crash
        quarantine = path.with_name(
            f"{path.name}.corrupt-{int(time.time())}")
        try:
            path.replace(quarantine)
            note = f"quarantined to {quarantine.name}"
        except OSError:
            note = "quarantine failed; registry ignored"
        _log.warning("shard peer registry corrupt (%s): %s", exc, note)
        return {"peers": {}, "path": str(path), "present": True,
                "recovery": [f"{type(exc).__name__}: {exc}; {note}"]}


def persist_peers(peers: Mapping[str, str],
                  home: str | Path | None = None,
                  environ: Mapping[str, str] | None = None) -> Path:
    """Atomically persist the peer registry (schema + timestamp)."""
    path = peers_path(home, environ)
    if path.is_symlink():
        raise ValueError("refusing to persist peers through a symlink")
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"schema": COMPOSITION_SCHEMA,
               "updated_at": time.time(),
               "peers": parse_peers(dict(peers))}
    tmp = path.with_name(path.name + ".tmp")
    if tmp.is_symlink():
        raise ValueError("refusing to persist peers through a symlink")
    tmp.write_text(json.dumps(payload, indent=2, sort_keys=True),
                   encoding="utf-8")
    tmp.replace(path)  # atomic rename: readers never see a torn file
    return path


def register_peer(node_id: str, url: str,
                  home: str | Path | None = None,
                  environ: Mapping[str, str] | None = None,
                  ) -> dict[str, str]:
    """Add/replace one peer in the durable registry (owner override)."""
    peers = dict(load_peer_registry(home, environ)["peers"])
    peers.update(parse_peers({node_id: url}))
    persist_peers(peers, home, environ)
    record_shard_outcome("shard_peer_register", True,
                         detail=f"registered {node_id}")
    return peers


def unregister_peer(node_id: str,
                    home: str | Path | None = None,
                    environ: Mapping[str, str] | None = None,
                    ) -> dict[str, str]:
    """Remove one peer from the durable registry (idempotent)."""
    peers = dict(load_peer_registry(home, environ)["peers"])
    existed = peers.pop(str(node_id), None) is not None
    persist_peers(peers, home, environ)
    record_shard_outcome("shard_peer_unregister", True,
                         detail=f"{node_id} existed={existed}")
    return peers


def discover_peers(explicit: Any = None, *,
                   home: str | Path | None = None,
                   environ: Mapping[str, str] | None = None,
                   ) -> dict[str, Any]:
    """Discover shard peers with source attribution.

    Precedence: ``explicit`` argument > ``NM_MESH_SHARD_PEERS`` >
    durable registry.  ``NM_HUB_URL`` is reported as an unresolved
    *candidate* (its node id is learned by probing, in
    :func:`attach_shard` / :func:`shard_status`), never guessed.
    """
    env = os.environ if environ is None else environ
    registry = load_peer_registry(home, env)
    sources: dict[str, str] = {}
    peers: dict[str, str] = {}
    for node, url in registry["peers"].items():
        peers[node] = url
        sources[node] = "registry"
    env_peers = parse_peers(env.get("NM_MESH_SHARD_PEERS") or "")
    for node, url in env_peers.items():
        peers[node] = url
        sources[node] = "env NM_MESH_SHARD_PEERS"
    for node, url in parse_peers(explicit).items():
        peers[node] = url
        sources[node] = "explicit"
    candidate = (env.get("NM_HUB_URL") or "").strip().rstrip("/")
    candidates = []
    if candidate and candidate not in peers.values():
        candidates.append({"url": candidate, "source": "env NM_HUB_URL",
                           "node_id": None,
                           "note": "probe learns the node id"})
    return {"peers": peers, "sources": sources,
            "candidates": candidates,
            "registry_path": registry["path"],
            "registry_recovery": registry["recovery"]}


# ---------------------------------------------------------------------------
# Probe: parallel lanes, honest per-peer verdicts
# ---------------------------------------------------------------------------

def probe_peers(peers: Mapping[str, str], *,
                sender: Callable[..., Any] | None = None,
                token: str = "", timeout: float = 5.0,
                workers: int | None = None) -> list[dict[str, Any]]:
    """Probe ``GET /mesh/shard/health`` on every peer in parallel.

    Per-key ordering: result *i* answers peer *i* (sorted by node
    id) however the lanes finish.  One dead peer never sinks or
    starves the probe of the others; every verdict is honest
    (``ok`` / ``unreachable`` / ``node_mismatch`` / ``auth`` /
    ``http_error``) and recorded under its true label.
    """
    items = sorted(parse_peers(dict(peers)).items())
    if not items:
        return []
    send = sender
    if send is None:
        from .shard_wire import _HttpSender
        send = _HttpSender()
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    def probe(item: tuple[str, str]) -> dict[str, Any]:
        node, url = item
        started = time.perf_counter()
        row: dict[str, Any] = {"node_id": node, "url": url,
                               "ok": False, "verdict": "unreachable"}
        try:
            status, _resp_headers, data = send(
                "GET", url + "/mesh/shard/health", None,
                dict(headers), float(timeout))
        except Exception as exc:  # noqa: BLE001 - verdict, not crash
            row["error"] = f"{type(exc).__name__}: {exc}"
        else:
            row["http_status"] = status
            if status in (401, 403):
                row["verdict"] = "auth"
            elif status >= 400 or not isinstance(data, dict):
                row["verdict"] = "http_error"
                row["error"] = str(
                    (data or {}).get("detail") or data)[:200]
            elif str(data.get("node_id") or "") != node:
                row["verdict"] = "node_mismatch"
                row["reported_node_id"] = data.get("node_id")
            else:
                row.update(ok=True, verdict="ok",
                           schema=data.get("schema"),
                           membership=len(data.get("membership")
                                          or []),
                           pending_outbox=data.get("pending_outbox"))
        row["latency_ms"] = round(
            (time.perf_counter() - started) * 1000, 2)
        if row["ok"]:
            record_shard_outcome("shard_peer_probe", True,
                                 detail=f"{node} ok",
                                 latency_ms=row["latency_ms"])
        else:
            record_shard_outcome(
                "shard_peer_probe", False,
                detail=f"{node} {row['verdict']}",
                latency_ms=row["latency_ms"], status="denied")
        return row

    width = workers or shard_sizing()["workers"]
    width = max(1, min(int(width), len(items)))
    if width == 1:
        return [probe(item) for item in items]
    with ThreadPoolExecutor(max_workers=width,
                            thread_name_prefix="nm-shard-probe",
                            work_kind="io") as pool:  # peer health waits
        return list(pool.map(probe, items))


def _probe_candidate(url: str, *, sender: Any, token: str,
                     timeout: float) -> dict[str, Any] | None:
    """Learn a candidate hub's node id from its health endpoint."""
    send = sender
    if send is None:
        from .shard_wire import _HttpSender
        send = _HttpSender()
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        status, _h, data = send("GET", url + "/mesh/shard/health",
                                None, headers, float(timeout))
    except Exception as exc:  # noqa: BLE001 - honest absence
        _log.debug("shard candidate %s unreachable: %s", url, exc)
        return None
    if status >= 400 or not isinstance(data, dict) \
            or not data.get("node_id"):
        return None
    return {"node_id": str(data["node_id"]), "url": url,
            "schema": data.get("schema")}


# ---------------------------------------------------------------------------
# The composed cluster: box + wire transport + discovery report
# ---------------------------------------------------------------------------

class ShardComposition:
    """A local shard box attached to its peer hubs over the wire.

    The owner surface: submit/get/ownership/membership/rebalance/
    retry_outbox/status.  Forwarding, replication, lease fencing
    and exactly-once semantics are the shard layer's; this class
    composes and reports, never re-implements.
    """

    def __init__(self, box: ShardBox, transport: ShardWireTransport,
                 report: dict[str, Any]) -> None:
        self.box = box
        self.transport = transport
        self.report = report
        self._closed = False
        self._lock = threading.Lock()

    @property
    def node_id(self) -> str:
        return self.box.node_id

    @property
    def peers(self) -> dict[str, str]:
        # The transport registers the local node for routing; the
        # owner-facing peer map is the *other* boxes.
        return {node: url for node, url in self.transport.peers.items()
                if node != self.node_id}

    def status(self) -> dict[str, Any]:
        """Composition status: peers, probe verdicts, box, wire."""
        return {
            "schema": COMPOSITION_SCHEMA,
            "node_id": self.node_id,
            "attached": not self._closed,
            "peers": self.peers,
            "sources": self.report.get("sources", {}),
            "probe": self.report.get("probe", []),
            "candidates": self.report.get("candidates", []),
            "registry_path": self.report.get("registry_path"),
            "registry_recovery": self.report.get(
                "registry_recovery", []),
            "membership": self.box.membership(),
            "ownership": self.box.ownership(),
            "box_metrics": self.box.metrics(),
            "wire_metrics": self.transport.metrics(),
            "pending_outbox": self.box.pending_outbox(),
            "sizing": shard_sizing(),
        }

    def submit(self, key: str, payload: dict[str, Any] | None = None,
               *, msg_id: str | None = None,
               owner_priority: bool = False,
               force_owner: str = "") -> Receipt:
        """Submit a key to its shard owner (forwarded if remote)."""
        return self.box.submit(key, payload, msg_id=msg_id,
                               owner_priority=owner_priority,
                               force_owner=force_owner)

    def submit_many(self, items: list[dict[str, Any]], *,
                    workers: int | None = None) -> list[Receipt]:
        """Parallel by shard group; per-shard FIFO; owner first."""
        return self.transport.submit_many(items, workers=workers)

    def get(self, key: str) -> dict[str, Any] | None:
        """Read a key from its current owner (local or peer hub)."""
        shard = shard_for_key(str(key), self.box.shard_count)
        ranked = self.box.ranking(shard)
        owner = ranked[0] if ranked else self.node_id
        try:
            value = self.transport.get(owner, str(key))
        except MeshError:
            if owner == self.node_id:
                raise
            value = self.box.get(str(key))  # replica/local fallback
        return value

    def ownership(self) -> list[dict[str, Any]]:
        """Per-shard owner/epoch view from the local box."""
        return self.box.ownership()

    def membership(self) -> list[dict[str, Any]]:
        """Lease membership view (ready/suspect/gone per node)."""
        return self.box.membership()

    def heartbeat(self) -> float:
        """Renew the local lease and gossip it to reachable peers."""
        return self.box.heartbeat()

    def retry_outbox(self) -> list[Receipt]:
        """Re-forward queued envelopes (msg_id dedupe-safe heal)."""
        receipts = self.box.retry_outbox()
        healed = sum(1 for r in receipts
                     if r.state in ("applied", "duplicate"))
        if receipts:
            record_shard_outcome(
                "shard_outbox_retry", healed == len(receipts),
                detail=f"{healed}/{len(receipts)} healed",
                status=(None if healed == len(receipts)
                        else "denied"))
        return receipts

    def rebalance(self, *, force: dict[int, str] | None = None,
                  ) -> dict[str, Any]:
        """Cross-machine rebalance over the wire (epoch-fenced)."""
        return self.transport.rebalance(force=force)

    def close(self, *, leave: bool = True,
              close_box: bool = True) -> None:
        """Leave the cluster (gossip) and close the box. Idempotent."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
        if leave:
            try:
                self.box.leave()
            except Exception:  # noqa: BLE001 - close is best-effort
                _log.debug("shard leave gossip failed", exc_info=True)
        if close_box:
            self.box.close()

    def __enter__(self) -> "ShardComposition":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


def attach_shard(node_id: str | None = None, *,
                 peers: Any = None,
                 box: ShardBox | None = None,
                 db_path: str | None = None,
                 home: str | Path | None = None,
                 environ: Mapping[str, str] | None = None,
                 token: str | None = None,
                 sender: Callable[..., Any] | None = None,
                 probe: bool = True,
                 timeout: float = 5.0,
                 shard_count: int | None = None,
                 weight: float = 1.0,
                 lease_seconds: float = 30.0,
                 retry_outbox_on_boot: bool = True,
                 ) -> ShardComposition:
    """Boot-attach this machine to its shard peers.  Never blocks
    on a dead peer: probe verdicts ride the report, the local box
    serves its own shards, forwards queue in the durable outbox.

    Node id: argument > ``NM_HUB_SHARD_NODE`` > box > hostname.
    Store: argument > ``NM_HUB_SHARD_DB`` > ``$NM_HOME/
    mesh_shard.db``.  Token: argument > ``NM_HUB_TOKEN``.
    """
    env = os.environ if environ is None else environ
    started = time.perf_counter()
    try:
        discovery = discover_peers(peers, home=home, environ=env)
        peer_map = dict(discovery["peers"])
        resolved_token = (token if token is not None
                          else env.get("NM_HUB_TOKEN") or "")
        # Learn candidate hub node ids (NM_HUB_URL) by probing.
        for candidate in discovery["candidates"]:
            learned = _probe_candidate(
                candidate["url"], sender=sender,
                token=resolved_token, timeout=timeout)
            if learned:
                peer_map[learned["node_id"]] = learned["url"]
                discovery["sources"][learned["node_id"]] = \
                    "env NM_HUB_URL (probed)"
                candidate["node_id"] = learned["node_id"]
        if box is None:
            node = (node_id or env.get("NM_HUB_SHARD_NODE")
                    or socket.gethostname() or "hub")
            store = (db_path or env.get("NM_HUB_SHARD_DB") or "")
            if not store:
                home_path = _home(home, env)
                home_path.mkdir(parents=True, exist_ok=True)
                store = str(home_path / "mesh_shard.db")
            elif store != ":memory:":
                Path(store).expanduser().parent.mkdir(
                    parents=True, exist_ok=True)
            kwargs: dict[str, Any] = {
                "weight": weight, "lease_seconds": lease_seconds}
            if shard_count:
                kwargs["shard_count"] = int(shard_count)
            box = ShardBox(str(node), db_path=store, **kwargs)
        # The local node is never its own wire peer.
        peer_map.pop(box.node_id, None)
        probe_rows = (probe_peers(peer_map, sender=sender,
                                  token=resolved_token,
                                  timeout=timeout)
                      if probe and peer_map else [])
        transport = ShardWireTransport(
            peer_map, token=resolved_token, sender=sender,
            timeout=max(float(timeout), 1.0))
        transport.attach(box)  # heartbeat + membership gossip
        report = {**discovery, "probe": probe_rows,
                  "node_id": box.node_id,
                  "attached_at": time.time()}
        composition = ShardComposition(box, transport, report)
        if retry_outbox_on_boot and box.pending_outbox():
            healed = composition.retry_outbox()
            report["boot_outbox_healed"] = sum(
                1 for r in healed
                if r.state in ("applied", "duplicate"))
        reachable = sum(1 for row in probe_rows if row["ok"])
        record_shard_outcome(
            "shard_attach", True,
            detail=f"node={box.node_id} peers={len(peer_map)} "
                   f"reachable={reachable}",
            latency_ms=(time.perf_counter() - started) * 1000)
        return composition
    except Exception as exc:
        record_shard_outcome(
            "shard_attach", False,
            detail=f"errored: {type(exc).__name__}: {exc}",
            latency_ms=(time.perf_counter() - started) * 1000,
            status="errored")
        raise


#: Composition-root alias (the name boot code reads naturally).
compose_shard = attach_shard


def shard_status(*, peers: Any = None,
                 home: str | Path | None = None,
                 environ: Mapping[str, str] | None = None,
                 token: str | None = None,
                 sender: Callable[..., Any] | None = None,
                 probe: bool = True,
                 timeout: float = 5.0) -> dict[str, Any]:
    """Read-only shard composition status (no box is opened).

    Discovery + optional parallel probe; the answer an owner
    needs before attaching: who the peers are, where they came
    from, and which of them answer honestly right now.
    """
    env = os.environ if environ is None else environ
    discovery = discover_peers(peers, home=home, environ=env)
    resolved_token = (token if token is not None
                      else env.get("NM_HUB_TOKEN") or "")
    peer_map = dict(discovery["peers"])
    for candidate in discovery["candidates"]:
        learned = _probe_candidate(candidate["url"], sender=sender,
                                   token=resolved_token,
                                   timeout=timeout)
        if learned:
            peer_map[learned["node_id"]] = learned["url"]
            discovery["sources"][learned["node_id"]] = \
                "env NM_HUB_URL (probed)"
            candidate["node_id"] = learned["node_id"]
    probe_rows = (probe_peers(peer_map, sender=sender,
                              token=resolved_token, timeout=timeout)
                  if probe and peer_map else [])
    return {"schema": COMPOSITION_SCHEMA,
            "node_id": env.get("NM_HUB_SHARD_NODE")
            or socket.gethostname(),
            "peers": peer_map, "sources": discovery["sources"],
            "candidates": discovery["candidates"],
            "probe": probe_rows,
            "reachable": sum(1 for r in probe_rows if r["ok"]),
            "registry_path": discovery["registry_path"],
            "registry_recovery": discovery["registry_recovery"],
            "sizing": shard_sizing()}


# ---------------------------------------------------------------------------
# Standalone proof: discovery/probe/attach/forward/recover, zero sockets
# ---------------------------------------------------------------------------

def _demo_wiring() -> dict[str, Any]:
    """Three hub services + composition attach via a fake sender."""
    from .shard_wire import HubShardService, fake_sender

    boxes = {name: ShardBox(name) for name in ("alpha", "beta",
                                               "gamma")}
    services = {name: HubShardService(box)
                for name, box in boxes.items()}
    cut: set[frozenset] = set()
    sender = fake_sender(services, cut=cut)
    peers = {name: f"http://{name}" for name in boxes}
    # Attach every box through the composition root (discovery via
    # explicit peers, probe, gossip) — the production path.
    compositions = {
        name: attach_shard(box=box, peers=peers, sender=sender,
                           environ={}, retry_outbox_on_boot=False)
        for name, box in boxes.items()}
    return {"boxes": boxes, "services": services, "cut": cut,
            "sender": sender, "peers": peers,
            "compositions": compositions}


def _close_wiring(wiring: dict[str, Any]) -> None:
    for composition in wiring["compositions"].values():
        composition.close(leave=False)
    for service in wiring["services"].values():
        service.close()


def demo() -> dict[str, Any]:
    """Standalone demo: attach, submit across owners, read back."""
    wiring = _demo_wiring()
    try:
        alpha = wiring["compositions"]["alpha"]
        receipts = alpha.submit_many(
            [{"key": f"demo:{i}", "payload": {"n": i}}
             for i in range(30)])
        applied = sum(1 for r in receipts
                      if r.state in ("applied", "duplicate"))
        value = alpha.get("demo:7")
        status = alpha.status()
        ok = applied == 30 and (value or {}).get("value") == {"n": 7}
        record_shard_outcome("shard_composition_demo", ok,
                             detail=f"{applied}/30 applied")
        return {"ok": ok, "applied": applied, "value": value,
                "peers": status["peers"],
                "probe": status["probe"],
                "membership": [m["node_id"]
                               for m in status["membership"]]}
    finally:
        _close_wiring(wiring)


def qa_self_check() -> dict[str, Any]:
    """QA gate: parse/discover/registry/probe/attach/forward/heal."""
    checks: list[dict[str, Any]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok),
                       "detail": detail})

    check("parse-pairs",
          parse_peers("a=http://a:1, b=http://b:2")
          == {"a": "http://a:1", "b": "http://b:2"})
    check("parse-json",
          parse_peers('{"a": "http://a"}') == {"a": "http://a"})
    try:
        parse_peers("no-equals-here")
        check("parse-rejects", False, "no refusal raised")
    except ValueError:
        check("parse-rejects", True)
    with tempfile.TemporaryDirectory() as tmp:
        register_peer("beta", "http://beta:8861", home=tmp,
                      environ={})
        found = discover_peers(home=tmp, environ={})
        check("registry-discovery",
              found["peers"] == {"beta": "http://beta:8861"}
              and found["sources"]["beta"] == "registry")
        env_found = discover_peers(
            home=tmp, environ={"NM_MESH_SHARD_PEERS":
                               "beta=http://other:9"})
        check("env-overrides-registry",
              env_found["peers"]["beta"] == "http://other:9")
        # Corrupt registry: quarantined, discovery still answers.
        peers_path(tmp, {}).write_text("{broken", encoding="utf-8")
        recovered = discover_peers(home=tmp, environ={})
        check("registry-recovery",
              recovered["peers"] == {}
              and bool(recovered["registry_recovery"]))
    wiring = _demo_wiring()
    try:
        alpha = wiring["compositions"]["alpha"]
        status = alpha.status()
        check("probe-honest",
              len(status["probe"]) == 2
              and all(row["ok"] for row in status["probe"]))
        check("membership-converged",
              {m["node_id"] for m in status["membership"]}
              == {"alpha", "beta", "gamma"})
        receipt = alpha.submit("qa:key", {"v": 1},
                               owner_priority=True)
        check("forward-applied",
              receipt.state in ("applied", "duplicate"),
              receipt.state)
        check("get-from-owner",
              (alpha.get("qa:key") or {}).get("value") == {"v": 1})
        # Cut every link from alpha: submit queues honestly, then
        # heal + retry_outbox applies exactly once.
        wiring["cut"].update({frozenset(("alpha", "beta")),
                              frozenset(("alpha", "gamma"))})
        queued = [alpha.submit(f"qa:cut:{i}", {"i": i})
                  for i in range(12)]
        check("cut-queues-or-local",
              all(r.state in ("applied", "queued")
                  for r in queued))
        wiring["cut"].clear()
        healed = alpha.retry_outbox()
        check("outbox-heals",
              alpha.box.pending_outbox() == 0
              and all(r.state in ("applied", "duplicate")
                      for r in healed),
              f"healed={len(healed)}")
        check("owner-unlimited-peers",
              len(parse_peers({f"n{i}": f"http://n{i}"
                               for i in range(200)})) == 200)
    finally:
        _close_wiring(wiring)
    ok = all(c["ok"] for c in checks)
    record_shard_outcome("shard_composition_qa", ok,
                         detail=f"{sum(c['ok'] for c in checks)}"
                                f"/{len(checks)} checks",
                         status=None if ok else "errored")
    return {"ok": ok, "checks": checks}


def speed_proof(n: int = 240) -> dict[str, Any]:
    """Parallel submit_many + parallel probe timing, measured."""
    wiring = _demo_wiring()
    try:
        alpha = wiring["compositions"]["alpha"]
        items = [{"key": f"speed:{i}", "payload": {"i": i}}
                 for i in range(n)]
        started = time.perf_counter()
        receipts = alpha.submit_many(items)
        elapsed = time.perf_counter() - started
        applied = sum(1 for r in receipts
                      if r.state in ("applied", "duplicate"))
        started = time.perf_counter()
        rows = probe_peers(wiring["peers"], sender=wiring["sender"])
        probe_s = time.perf_counter() - started
        return {"ok": applied == n, "submitted": n,
                "applied": applied,
                "submit_many_s": round(elapsed, 4),
                "per_submit_ms": round(elapsed * 1000 / n, 3),
                "probe_peers": len(rows),
                "probe_s": round(probe_s, 4),
                "sizing": shard_sizing()}
    finally:
        _close_wiring(wiring)


def health() -> dict[str, Any]:
    """Composition health: discovery shape + sizing, no attach."""
    status = shard_status(probe=False)
    return {"ok": True, "schema": COMPOSITION_SCHEMA,
            "specialists": [s["name"] for s in SPECIALISTS],
            "peers": status["peers"], "sources": status["sources"],
            "candidates": status["candidates"],
            "registry_path": status["registry_path"],
            "sizing": status["sizing"]}


def main(argv: Sequence[str] | None = None) -> int:
    """CLI: ``python -m nomorals.mesh.composition [verb]``."""
    parser = argparse.ArgumentParser(
        prog="python -m nomorals.mesh.composition",
        description="Shard composition standalone proof / doctor.")
    parser.add_argument("action", nargs="?", default="demo",
                        choices=["demo", "doctor", "health", "qa",
                                 "speed", "status", "json"])
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.action == "health":
            print(json.dumps(health(), indent=2, default=str))
            return 0
        if args.action == "status":
            print(json.dumps(shard_status(), indent=2, default=str))
            return 0
        if args.action in ("doctor", "qa"):
            qa = qa_self_check()
            print(json.dumps({"qa": qa, "health": health()},
                             indent=2, default=str))
            return 0 if qa["ok"] else 1
        if args.action == "speed":
            print(json.dumps(speed_proof(), indent=2, default=str))
            return 0
        result = demo()
        print(json.dumps(result, indent=2, default=str))
        return 0 if result["ok"] else 1
    except Exception as exc:  # noqa: BLE001 - named failure, exit 1
        record_shard_outcome(
            "shard_composition_standalone", False,
            detail=f"errored: {type(exc).__name__}: {exc}",
            status="errored")
        print(f"shard composition proof failed: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
