"""The mesh department: a complete corporation, one system.

Specialists: node registry/presence (``node.py``), task dispatch
over the durable queue (``tasks.py``), transports local + HTTP hub
(``transport.py`` / ``http_transport.py``), multi-box shard
forwarding execution (``shard.py`` — HRW ownership, lease/heartbeat,
forward-to-owner, inbox replication/ack, rebalance handoff with
epoch fencing), and the error language (``errors.py``).

This module is the department around them: specialist registry
covering every module, true-label learning through
``nomorals.core.department_learning``, health/metrics/QA/speed
surfaces, and a standalone proof
(``python -m nomorals.mesh.department health|qa|speed|demo|learning``)
that runs in-process + loopback only — no credentials, no external
network.  Capability is identical on every profile; only parallel
width adapts (``NM_MESH_SHARD_WORKERS`` / runtime tune).  Truly
free: nothing here filters what the owner dispatches or shards.
"""
from __future__ import annotations

import json
import sys
from typing import Any

__all__ = [
    "DEPARTMENT", "SCHEMA", "MODULES", "CAPABILITIES", "SPECIALISTS",
    "TOOL_SPEC", "specialist_registry", "capability_matrix",
    "record_mesh_outcome", "learning_stats", "department_status",
    "health", "qa_self_check", "speed_proof", "demo", "main",
]

DEPARTMENT = "mesh"
SCHEMA = "mesh-department/1"
MODULES = ("__init__", "errors", "node", "tasks", "transport",
           "http_transport", "shard", "shard_wire", "department")
CAPABILITIES = (
    "node_registry", "presence", "capability_routing",
    "task_dispatch", "task_heartbeat", "retry_policy", "dedupe",
    "dead_letter", "orphan_retarget", "local_transport",
    "http_transport", "circuit_breaker", "shard_ownership",
    "shard_forwarding", "inbox_replication", "rebalance_handoff",
    "lease_fencing", "shard_wire_server", "shard_wire_client",
    "owner_lane", "exactly_once", "learning", "health_qa",
    "speed_proof",
)

SPECIALISTS = (
    {"name": "node-registry", "unit": "node",
     "capabilities": ("node_registry", "presence",
                      "capability_routing"),
     "entrypoint": "nomorals.mesh.node.NodeRegistry",
     "description": "Durable nodes, 3-state presence, labels, "
                    "selector routing."},
    {"name": "task-dispatch", "unit": "tasks",
     "capabilities": ("task_dispatch", "task_heartbeat",
                      "retry_policy", "dedupe", "dead_letter",
                      "orphan_retarget"),
     "entrypoint": "nomorals.mesh.tasks.MeshTasks",
     "description": "Leased durable tasks, Temporal heartbeats, "
                    "declarative retry, least-loaded selector."},
    {"name": "transports", "unit": "transport",
     "capabilities": ("local_transport", "http_transport",
                      "circuit_breaker"),
     "entrypoint": "nomorals.mesh.transport.Transport",
     "description": "Local shared-DB + HTTP hub, jittered retry, "
                    "single-probe circuit breaker, checkout pool."},
    {"name": "http-hub-transport", "unit": "http_transport",
     "capabilities": ("http_transport", "circuit_breaker"),
     "entrypoint": "nomorals.mesh.http_transport.HttpTransport",
     "description": "Hub wire client: jittered retry, checkout "
                    "connection pool, single-probe circuit."},
    {"name": "shard-forwarding", "unit": "shard",
     "capabilities": ("shard_ownership", "shard_forwarding",
                      "inbox_replication", "rebalance_handoff",
                      "lease_fencing"),
     "entrypoint": "nomorals.mesh.shard.ShardCluster",
     "description": "Multi-box HRW shard execution: forward to "
                    "owner, replicated inbox/ack, handoff fencing."},
    {"name": "shard-wire", "unit": "shard_wire",
     "capabilities": ("shard_wire_server", "shard_wire_client",
                      "owner_lane", "exactly_once",
                      "lease_fencing", "rebalance_handoff"),
     "entrypoint": "nomorals.mesh.shard_wire.ShardWireTransport",
     "description": "Cross-machine shard transport through hub "
                    "/mesh/shard/* endpoints: idempotent retries, "
                    "owner lane, honest errors."},
    {"name": "error-language", "unit": "errors",
     "capabilities": ("health_qa",),
     "entrypoint": "nomorals.mesh.errors.MeshError",
     "description": "Machine-readable codes + retryable hints."},
    {"name": "department", "unit": "department",
     "capabilities": ("learning", "health_qa", "speed_proof"),
     "entrypoint": "nomorals.mesh.department.health",
     "description": "Learning ledger, health/QA/speed proof."},
)

TOOL_SPEC = {
    "name": "mesh_department",
    "description": "Mesh department: nodes/tasks/transports/shard "
                   "forwarding status, health, QA, speed, learning.",
    "actions": ["status", "health", "qa", "speed", "demo",
                "learning", "capabilities"],
    "department": DEPARTMENT,
}


def specialist_registry() -> list[dict[str, Any]]:
    return [dict(s) for s in SPECIALISTS]


def capability_matrix() -> dict[str, Any]:
    covered = {c for s in SPECIALISTS for c in s["capabilities"]}
    return {"department": DEPARTMENT, "modules": list(MODULES),
            "capabilities": list(CAPABILITIES),
            "covered": sorted(covered),
            "uncovered": [c for c in CAPABILITIES if c not in covered],
            "specialists": specialist_registry()}


def record_mesh_outcome(action: str, success: bool, **kwargs: Any
                        ) -> dict[str, Any]:
    from .shard import record_shard_outcome
    return record_shard_outcome(action, success, **kwargs)


def learning_stats() -> dict[str, Any]:
    from .shard import learning_stats as _stats
    return _stats()


def qa_self_check() -> dict[str, Any]:
    """Shard execution QA + registry coverage + task-queue smoke."""
    from .shard import qa_self_check as shard_qa
    checks = list(shard_qa()["checks"])
    from .shard_wire import qa_self_check as wire_qa
    checks.extend(
        {**c, "name": f"wire: {c['name']}"}
        for c in wire_qa()["checks"])
    matrix = capability_matrix()
    checks.append({"name": "every capability owned",
                   "ok": not matrix["uncovered"],
                   "detail": str(matrix["uncovered"])})
    checks.append({"name": "every module covered",
                   "ok": {s["unit"] for s in SPECIALISTS}
                   >= set(MODULES) - {"__init__"},
                   "detail": ""})
    # task queue smoke on a throwaway in-memory database
    try:
        from ..storage.db import Database
        from .transport import LocalTransport
        transport = LocalTransport(Database(":memory:"))
        node = transport.register("qa", platform="linux",
                                  capabilities=["gpu"],
                                  labels={"region": "eu"})
        job = transport.dispatch("qa.echo", {"n": 1},
                                 origin_node="qa",
                                 target_capabilities=["gpu"],
                                 target_labels={"region": "eu"})
        polled = transport.poll(node.node_id)
        ok = bool(polled and polled[0].job_id == job
                  and polled[0].lease_token)
        if ok:
            landed = transport.complete(
                job, result={"ok": True},
                lease_token=polled[0].lease_token)
            ok = bool(landed and transport.result(job) == {"ok": True})
        checks.append({"name": "task dispatch/poll/fenced complete",
                       "ok": ok, "detail": ""})
    except Exception as exc:  # noqa: BLE001 - QA reports, never hides
        checks.append({"name": "task dispatch/poll/fenced complete",
                       "ok": False,
                       "detail": f"{type(exc).__name__}: {exc}"})
    ok_all = all(c["ok"] for c in checks)
    record_mesh_outcome("department_qa", ok_all,
                        status=None if ok_all else "errored")
    return {"ok": ok_all, "department": DEPARTMENT, "checks": checks,
            "capability_matrix": matrix}


def speed_proof() -> dict[str, Any]:
    from .shard import speed_proof as shard_speed
    return shard_speed()


def demo() -> dict[str, Any]:
    from .shard import demo as shard_demo
    return shard_demo()


def department_status() -> dict[str, Any]:
    return {"department": DEPARTMENT, "schema": SCHEMA,
            "capability_matrix": capability_matrix(),
            "learning": learning_stats()}


def health() -> dict[str, Any]:
    qa = qa_self_check()
    return {"ok": qa["ok"], "department": DEPARTMENT,
            "checks_failed": [c["name"] for c in qa["checks"]
                              if not c["ok"]]}


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    verb = args[0] if args else "health"
    verbs = {"health": health, "qa": qa_self_check,
             "speed": speed_proof, "demo": demo,
             "learning": learning_stats,
             "status": department_status,
             "capabilities": capability_matrix}
    if verb not in verbs:
        print("usage: python -m nomorals.mesh.department "
              "[health|qa|speed|demo|learning|status|capabilities]")
        return 2
    data = verbs[verb]()
    print(json.dumps(data, indent=2, default=str))
    return 0 if data.get("ok", True) is not False else 1


if __name__ == "__main__":
    raise SystemExit(main())
