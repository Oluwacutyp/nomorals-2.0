# Sync department

Multi-device state replication — HLC-ordered, per-field last-write-wins
records plus typed namespaces — run as a complete corporation. Push only
pushes, pull only pulls; an unconfigured peer answers honestly, never a
fabricated sync.

## Pipeline departments

| Stage | Sub-department | Module | Responsibility |
|---|---|---|---|
| 1 | intake | `config.py` | env/settings caps, modes, peer configuration |
| 2 | store | `store.py` | HLC versioned KV, tombstones, per-field clocks, digest/diff, tombstone GC; per-key striped locks make merges atomic under concurrency |
| 3 | merge | `namespaces.py` | typed namespaces (map/list/counter), visible conflicts, deterministic merge |
| 4 | replicate | `engine.py` | chunked checkpointed push/pull, retry/backoff, monotonic per-peer cursors, history + retention, AutoSync |
| 5 | persistence | `ns_store.py` | namespace persistence on the sync store |
| 6 | producers | `producers.py` | publish/apply real organ state via namespaces |
| 7 | transport | `http_peer.py` | HTTP hub peer, timeout/retry discipline |
| 8 | surface | `surface.py` + `cli.py` | session construction, chat control, `nm sync` ops |
| 9 | jobs | `jobs.py` | interval sync job + live AutoSync lifecycle |
| 10 | corporation | `department.py` | pipeline registry, durable ledger, metrics/health/audit, learning, QA, standalone proof, parallel peer lanes |

## Durable state

Replication truth lives in the store/engine SQLite tables
(`sync_records`, `sync_progress`, `sync_history`). The department ledger
(`$NM_HOME/sync/department_state.json`, schema
`nomorals.sync.department/v1`, atomic write, corrupt-file quarantine +
recovery) carries per-action metrics and the audit trail — observability,
never a parallel truth. `NM_SYNC_DEPT_STATE` relocates it,
`NM_SYNC_AUDIT_MAX` bounds the audit (`0` = unlimited).

## Speed (never design-down)

`SyncEngine.sync_all` replicates peers **in parallel** on
`core.lanes.PriorityLaneExecutor` lanes: per-peer FIFO ordering, aging so
no peer starves, explicit backpressure, and background peers barred from
the reserved owner-interactive lane (`owner_peer=`) so the owner's peer
never waits behind a slow background hub. Per-key striped store locks
keep concurrent merges correct without serialising unrelated keys.
Cursors are monotonic in SQL — a checkpoint race can never rewind
replication. `NM_SYNC_WORKERS` overrides lane width without limit
(`0` = sized to the work); every profile replicates everything — only
width adapts.

## Learning

Every sync run records into `core.department_learning` under its true
label: completed = success, errored = failure, auth refusal = denied
(access-path, never incompetence). `learning_stats()` consumes
`department_learning_stats` + `evolution_targets` so the department acts
on what it learned. Brain tool `sync_department`
(`health|metrics|learning|qa|demo|specialists|audit`) exposes the
corporation; the `sync` tool remains the replication surface.

## Standalone proof

```bash
python -m nomorals.sync          # convergence, lanes vs serial, merge safety, recovery
python -m nomorals.sync doctor   # QA gate + health
python -m nomorals.sync json
```
