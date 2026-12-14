# vCPU / shard inventory — what already existed, what was idle, what was wired in

Written during the phase-2 vCPU-spawn round (branch `feat/vcpu-spawn`),
after the user's 2026-12-13 correction: **vCPUs and shards already exist
and sit idle — wire the existing ones into real use first, extend only
where genuinely missing.** This doc is the inventory that correction
asked for, with the verdict per item and the evidence.

## What existed

| Existing thing | Where | Used by the chat path before this round? | Verdict |
|---|---|---|---|
| `Workspace` in-process vCPU farm (thread fleet, autoscaler, per-core load/queue) | `nomorals/workspace/workspace.py` | **No — idle for chat.** Used only by `/workspace` surfaces, brain tools, and missions. The chat path ran on `PartnerRuntime._pool` (2–4 threads) + `_owner_pool` (1). | **Wired in.** The `ConversationRouter` (callable mode) runs turns on `Workspace.submit` — the same farm, no new thread machinery for chat. |
| `RemoteFarm` / `RemoteWorker` (cross-machine farm) | `nomorals/workspace/remote_vcpu.py` | No. Local-thread runners by default, only when workers attached; chat never used it. | **Wired in as the transport.** `HubEnvelopeRunner` / `make_remote_farm_runner` fill the `RemoteFarm runner=` slot over the durable mesh queue. No new transport invented. |
| `fanout.map_reduce` job shards (default 5 shards) | `nomorals/fanout.py` (approx.) | No — and not chat-shaped. These are *job* shards for research/swarm work, not per-chat capacity. | **Left alone.** No chat-shard system existed; the per-chat capacity the user wants is the router + Workspace farm, not job fanout. |
| Scheduler per-tick worker pools | scheduler | No — job pools, not chat. | Left alone. |
| `PartnerRuntime._pool` + `_owner_pool` | `nomorals/agents/partner/runtime.py` | **Yes — the ONLY thing serving chat, and the bottleneck.** 2–4 workers by profile tune, one pump per chat, no turn deadline (hang-fix added the watchdog). | **Kept as fallback.** The router composes with it: router first, pool on any router failure (`on_message` falls back and records the failure). |
| Mesh `NodeRegistry` / `MeshTasks` (durable leased JSON queue) | `nomorals/mesh/` | Used by mesh sync, not by chat execution. | **Reused.** BoxRegistry mirrors the NodeRegistry shape; the hub envelope runner rides `MeshTasks`. |

## What phase 1 added, audited against "don't build on top of idle ones"

* `nomorals/workspace/spawn.py` — `BoxRegistry` / `BoxFarm` /
  `LocalProcessPool` / `ConversationRouter` / `HubEnvelopeRunner`.
  * **Kept, slimmed in spirit:** the router's callable mode reuses the
    existing Workspace farm (no new threads for chat). What is genuinely
    new and missing: **process isolation** (a crashed worker process
    can't take the brain down — threads can't offer that), **durable
    box records** (SQLite `spawn_boxes`, ready→suspect→gone), and
    **remote boxes** (a box pulls work via the mesh poller; the old
    farm had no remote execution at all).
  * **Not built:** no new chat thread pool, no new shard system, no
    replacement pump. The hang-fix pump watchdog is composed with,
    never replaced.

## What phase 2 wired in (this round)

* **Router into the chat path** (`runtime.py`): `on_message` submits
  each turn to `ConversationRouter.submit_turn` (per-chat FIFO strict,
  owner lane, pump watchdog untouched); any router failure falls back
  to the old pool and is recorded. Env `NM_VCPU_ROUTER` (default on)
  disables it.
* **Surfaces:** `/workspace` verbs `boxes` / `spawn` / `shed` /
  `workers` / `metrics` (+ hub render rows for boxes, pools, router,
  measured reply latency); `nm workspace` CLI verbs (same set);
  `workspace_status` / `workspace_control` brain tools (boxes, router,
  rate limits, Prometheus text); `/status` farm line via
  `Workspace.summary_line()` (best-effort, never creates a farm to
  render one) + a rate-limit line only when drops/chatter fired;
  `/syshealth` (new — **not** `/health`, which is patient health):
  HealthChecker liveness + readiness probes plus farm, router, and
  gateway drops.
* **Metrics:** `spawn_metrics_summary()` + `spawn_prometheus()` in
  `spawn.py`; the `MetricsExporter` is wired opt-in via
  `NM_METRICS_EXPORT_PATH` in `PartnerRuntime.start()` / `stop()`.
* **Rate-limit silence fix (2026-12-13, proven mechanism):** machine
  chatter (MT5 warmup lines from the external XAUUSD signal bot) is
  filtered before the window; windows are per-sender-per-chat; owner
  senders are learned; every drop is registered (durable
  `gateway_drops` table + ring + `/syshealth` + `workspace_status`);
  recovery verified by test (window recovers after the hour).
  See `tests/test_gateway_rate_limit_silence.py` — the screenshot
  reproduction (128 warmup messages + owner `/status`, no owner
  config) delivers only the `/status`.

## Measured load (this machine, `tests/test_vcpu_spawn_surfaces.py`)

* **5 groups, one 0.5 s command each, via the router:** total
  **1.00 s** (serial would be 2.50 s). Every chat's turn started
  within the first second; per-chat FIFO still strict.
* **24 turns (8 chats × 3, 0.2 s work):** old 4-worker pool —
  wall 1.25 s, p50 0.20 s, p95 0.24 s, mean 0.21 s. Router+farm —
  wall 1.62 s, p50 0.20 s, p95 0.20 s, mean 0.20 s. Per-turn latency
  is identical; the wall gap is farm size on this box (the farm
  runs fewer workers than the 4-thread pool here), not router
  overhead — the router adds no per-turn latency.

## Open items (honest, not papered over)

* Remote-box execution depends on the far box running
  `poll_and_execute` against the same hub/mesh DB — no
  bootstrap/provisioning for that poller exists yet.
* A real hub-HTTP end-to-end run (not shared-DB) has not been
  exercised.

**Closed 2026-12-14 (feat/documented-gaps):** both items above.
`scripts/spawn_remote_box.py` is the runnable far-side poller
(shared-DB `--db` path or HTTP `--hub-url` path, registers the box
and heartbeats). The hub-HTTP run is real now: `HttpTransport`
grew a working `result()` (`GET /mesh/job`) and `wait_for_result()`
(`GET /mesh/wait`), `dispatch` forwards the full option set, and
`nomorals.mesh.tasks.TransportTasks` presents any transport as the
`MeshTasks` shape the spawn code expects. Tests:
`tests/test_vcpu_spawn.py::TestHubHttpEndToEnd` (real HTTP hub on
loopback) and `TestSpawnRemoteBoxScript`. See
`docs/VCPU_REMOTE_BOX.md`.
* After-hours silence + DB-close/self-stop: **open investigation,
  separate from the proven rate-limit case** (user walk-back
  2026-12-13 16:52). Ruled out so far: logging queue death (no
  `queue=True` anywhere), adapter supervision gaps
  (`_run_guarded` restarts clean returns/crashes, gives up only
  after 10 quick deaths), wedged DB lock (WAL + RLock timeouts).
  The one matching path, `_reexec_or_exit` (restart path only),
  is now loud on failure (log + `record_failure` + flush before
  exit). The next occurrence is diagnosable: every arrival and
  drop now leaves a durable, queryable trace.
