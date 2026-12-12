"""Mesh: the device mesh (nodes + durable task queue), as a brain tool.

A thin surface over :mod:`nomorals.mesh` — the organ owns presence
(ready → suspect → gone), the leased task queue, retry policies and
capability routing; the tool only routes arguments and shapes the
reply. Local transport over the shared database by default; pass
``params.hub_url`` (or set ``NM_HUB_URL``) to talk to a remote hub
over HTTP instead.

Actions: nodes=<presence table>; register=<register this node,
params=<{platform, capabilities, labels}>>; heartbeat=<heartbeat a
node, node=<node-id>>; dispatch=<queue a task, params=<{task_type,
payload, target_node, priority, dedupe_key}>>; poll=<claim tasks for
a node, node=<node-id>, params=<{batch}>>; complete=<finish a task,
params=<{job_id, result}>>; fail=<fail a task, params=<{job_id, error,
retry}>>; pending=<queued tasks, params=<{node}>>; prune=<drop stale
nodes>; stats=<transport stats>.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from ..core.policy import Capability
from ..mesh import HttpTransport, LocalTransport, MeshTasks, NodeRegistry
from ..storage.db import Database

__all__ = ["register", "mesh", "mesh_sync"]

_ACTIONS = ("nodes", "register", "heartbeat", "dispatch", "poll",
            "complete", "fail", "pending", "prune", "stats")


def _params(params: dict | None) -> dict:
    return dict(params or {})


def _db() -> Database:
    home = Path(os.environ.get("NM_HOME") or Path.home() / ".nomorals")
    home.mkdir(parents=True, exist_ok=True)
    return Database(str(home / "nomorals.db"))


def _transport(kwargs: dict[str, Any]) -> Any:
    """Local transport by default; hub_url / NM_HUB_URL switches to HTTP."""
    args = _params(kwargs.get("params"))
    hub_url = (str(kwargs.get("hub_url") or args.get("hub_url") or "")
               .strip() or os.environ.get("NM_HUB_URL", "").strip())
    if hub_url:
        token = (str(kwargs.get("token") or args.get("token") or "")
                 .strip() or os.environ.get("NM_HUB_TOKEN", "").strip())
        return HttpTransport(hub_url, token=token, timeout=15.0)
    return LocalTransport(_db())


def mesh(action: str = "nodes", **kwargs: Any) -> dict[str, Any]:
    """The mesh family, as a plain function (sync — the organ is sync)."""
    action = (action or "nodes").lower()
    if action not in _ACTIONS:
        raise ValueError(f"unknown mesh action {action!r}; "
                         f"use one of {', '.join(_ACTIONS)}")
    args = _params(kwargs.get("params"))
    transport = _transport(kwargs)
    try:
        if action == "nodes":
            nodes = transport.active_nodes()
            return {"ok": True, "nodes": [n.to_dict() for n in nodes],
                    "count": len(nodes)}
        if action == "register":
            name = str(kwargs.get("node") or args.get("name") or "devon")
            if hasattr(transport, "nodes"):
                # Local transport: the registry takes labels too.
                node = transport.nodes.register(
                    name,
                    platform=str(args.get("platform") or ""),
                    capabilities=list(args.get("capabilities") or []),
                    labels=dict(args.get("labels") or {}))
            else:
                node = transport.register(
                    name,
                    platform=str(args.get("platform") or ""),
                    capabilities=list(args.get("capabilities") or []))
            return {"ok": True, "node": node.to_dict()}
        if action == "heartbeat":
            node_id = str(kwargs.get("node") or args.get("node_id") or "")
            if not node_id:
                raise ValueError("heartbeat needs node=<node-id>")
            transport.heartbeat(node_id)
            return {"ok": True, "node": node_id, "heartbeat": True}
        if action == "dispatch":
            task_type = str(args.get("task_type")
                            or kwargs.get("task_type") or "")
            if not task_type:
                raise ValueError("dispatch needs params.task_type")
            payload = dict(args.get("payload") or {})
            origin = str(args.get("origin_node") or "devon")
            target = args.get("target_node")
            priority = int(args.get("priority") or 0)
            if hasattr(transport, "tasks"):
                job_id = transport.tasks.dispatch(
                    task_type, payload, origin_node=origin,
                    target_node=target, priority=priority,
                    dedupe_key=args.get("dedupe_key"))
            else:
                # Remote hub: the HTTP transport has no dedupe seam.
                job_id = transport.dispatch(
                    task_type, payload, origin_node=origin,
                    target_node=target, priority=priority)
            return {"ok": True, "job_id": job_id}
        if action == "poll":
            node_id = str(kwargs.get("node") or args.get("node_id") or "")
            if not node_id:
                raise ValueError("poll needs node=<node-id>")
            claimed = transport.poll(node_id,
                                     batch=int(args.get("batch") or 5))
            return {"ok": True, "node": node_id,
                    "tasks": [t.to_dict() for t in claimed],
                    "count": len(claimed)}
        if action == "complete":
            job_id = str(args.get("job_id") or kwargs.get("job_id") or "")
            if not job_id:
                raise ValueError("complete needs params.job_id")
            transport.complete(job_id, args.get("result"))
            return {"ok": True, "job_id": job_id, "completed": True}
        if action == "fail":
            job_id = str(args.get("job_id") or kwargs.get("job_id") or "")
            if not job_id:
                raise ValueError("fail needs params.job_id")
            transport.fail(job_id, str(args.get("error") or ""),
                           retry=bool(args.get("retry", True)))
            return {"ok": True, "job_id": job_id, "failed": True}
        if action == "pending":
            if not hasattr(transport, "tasks"):
                return {"ok": False, "error":
                        "pending: not supported over the HTTP transport — "
                        "ask the hub for /mesh/stats instead"}
            node = args.get("node")
            pending = transport.tasks.list_live(
                node_id=node,
                limit=int(args.get("limit") or 50))
            return {"ok": True, "tasks": [t.to_dict() for t in pending],
                    "count": len(pending)}
        if action == "prune":
            if not hasattr(transport, "db"):
                return {"ok": False, "error":
                        "prune: not supported over the HTTP transport"}
            registry = NodeRegistry(transport.db)
            stale_after = float(args.get("stale_after") or 0)
            pruned = (registry.prune(stale_after=stale_after)
                      if stale_after > 0 else registry.prune())
            return {"ok": True, "pruned": pruned}
        # stats
        return {"ok": True, "stats": transport.stats()}
    finally:
        try:
            transport.close()
        except Exception:  # noqa: BLE001 - close never masks the result
            pass


def mesh_sync(action: str = "nodes", **kwargs: Any) -> dict[str, Any]:
    """Sync entry — the registry, the chat handler and the CLI call this."""
    try:
        return mesh(action, **kwargs)
    except Exception as exc:  # noqa: BLE001 - chat replies, never traces
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def register(registry: Any) -> None:
    """Attach the mesh family to a registry."""
    @registry.register(
        "mesh",
        description=(
            "The device mesh — phone/cloud node presence and the "
            "durable leased task queue. Actions: nodes=<presence "
            "table>; register=<register this node, params=<{platform, "
            "capabilities, labels}>>; heartbeat=<heartbeat a node, "
            "node=<node-id>>; dispatch=<queue a task, params="
            "<{task_type, payload, target_node, priority, "
            "dedupe_key}>>; poll=<claim tasks for a node, node="
            "<node-id>, params=<{batch}>>; complete=<finish a task, "
            "params=<{job_id, result}>>; fail=<fail a task, params="
            "<{job_id, error, retry}>>; pending=<queued tasks, "
            "params=<{node}>>; prune=<drop stale nodes>; stats=<"
            "transport stats>. Local database by default; hub_url "
            "(or NM_HUB_URL) talks to a remote hub. (The /mesh chat "
            "command and `nm mesh` CLI drive the same mesh.)"
        ),
        capability=Capability.SYS_CONFIG,
    )
    def mesh_tool(action: str = "nodes", node: str = "",
                  hub_url: str = "", params: dict | None = None,
                  task_type: str = "", job_id: str = "") -> dict[str, Any]:
        return mesh_sync(action, node=node, hub_url=hub_url, params=params,
                         task_type=task_type, job_id=job_id)
