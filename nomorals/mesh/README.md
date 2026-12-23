# Mesh department

Device mesh + multi-box shard forwarding, one system.

| Specialist | Module | Responsibility |
|---|---|---|
| node-registry | `node.py` | Durable nodes, 3-state presence (ready/suspect/gone), labels, selector routing |
| task-dispatch | `tasks.py` | Leased durable tasks, Temporal heartbeats, declarative retry policy (delay governs), dedupe, dead-letter, orphan retarget |
| transports | `transport.py`, `http_transport.py` | Local shared-DB + HTTP hub; jittered retry, checkout connection pool, single-probe circuit breaker |
| shard-forwarding | `shard.py` | HRW shard ownership, node lease/heartbeat, forward-to-owner, inbox replication/ack, rebalance handoff + epoch fencing, replica promotion |
| error-language | `errors.py` | Machine-readable codes + retryable hints |
| department | `department.py` | Specialist registry, true-label learning, health/QA/speed |

## Shard forwarding

```python
from nomorals.mesh.shard import ShardBox, ShardCluster
boxes = [ShardBox(f"box-{i}") for i in range(3)]
cluster = ShardCluster(boxes); cluster.bootstrap()
receipt = cluster.submit("box-0", "group:42", {"n": 1})
# receipt.owner executed it, receipt.replica_acked says whether the
# replica shadow copy acked; dedupe by msg_id is exactly-once.
cluster.add(ShardBox("box-3")); cluster.rebalance()  # handoff+fencing
```

Standalone proof (in-process + 127.0.0.1 loopback, no credentials):

```
python -m nomorals.mesh.shard health|qa|speed|demo|learning
python -m nomorals.mesh.department health|qa|speed|status
nm mesh shard health --json
nm mesh nodes --all|--suspect · dispatch --capabilities/--labels ·
  stats · dead · retry-dead · cancel · result · wait · prune --retarget
```

Owner sovereignty: `force_owner=` per submit/rebalance,
`NM_MESH_SHARD_WORKERS` width pin, `NM_MESH_SHARD_MAX_PAYLOAD_BYTES=0`
unlimited. Capability never designs down by profile; only parallel
width adapts. Known gap (outside mesh ownership): the hub HTTP
server exposes no deregister/cancel/stats endpoints, so those verbs
are local-transport only and say so.
