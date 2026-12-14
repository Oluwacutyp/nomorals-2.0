# Remote boxes — the far side of vCPU spawning

Closed 2026-12-14 (documented-gaps round) the two open items from
`docs/vcpu-spawn-inventory.md`: **no bootstrap for the far-box poller**
and **no real hub-HTTP end-to-end run**.

## What was missing (and why it was not a one-line fix)

The pieces existed but did not join up:

- The hub server (`nomorals/hub/server.py`, `nm mesh serve`) exposes
  the full `/mesh/*` surface, including `GET /mesh/job` (with the
  stored result) and `GET /mesh/wait` (server-side long-poll wait).
- The HTTP client (`nomorals/mesh/http_transport.py`) implemented the
  `Transport` interface — except `result()` raised `MeshError`
  unconditionally ("hub does not expose task results"), there was no
  `wait_for_result` at all, and `dispatch` forwarded only 5 of the 11
  fields the server honours (dedupe key, delay, max attempts, expiry
  and target selectors were silently dropped).
- The spawn code (`HubEnvelopeRunner`, `poll_and_execute`) takes a
  `MeshTasks`, and nothing presented a `Transport` as one.

## What now exists

- `nomorals/mesh/http_transport.py` — `result()` reads `GET /mesh/job`
  (unknown job → `TaskNotFound`, matching the local path);
  `wait_for_result()` long-polls `GET /mesh/wait` (unknown →
  `TaskNotFound`, timeout → `TimeoutError`, died/cancelled →
  `MeshError`); `dispatch` forwards the full option set. The 404
  `job_not_found` code maps to `TaskNotFound` in
  `_translate_http_error`.
- `nomorals/mesh/transport.py` — the `Transport` ABC's `dispatch`
  carries the full option set; a concrete `wait_for_result` default
  (polls `result()`; transports with a server-side wait override it);
  `LocalTransport` delegates `wait_for_result` to its queue (exact
  terminality) and forwards the full dispatch options.
- `nomorals/mesh/tasks.py` — `TransportTasks`: a `MeshTasks`-shaped
  view over any backend (`MeshTasks` or `Transport`). Options a
  backend cannot honour raise instead of being silently dropped
  (`retry_policy` / `max_depth` are `MeshTasks`-only; `lease_seconds`
  is honoured locally and is the hub's server-side default over HTTP).
- `scripts/spawn_remote_box.py` — the runnable far-side poller:
  registers the box in `BoxRegistry` (kind `hub` over HTTP, `mesh`
  over a shared DB), heartbeats, loops `poll_and_execute`.
  `--once` runs a single round (smoke test / cron).

## Running a remote box

On the hub box:

```
nm mesh serve --host 0.0.0.0 --port 8861   # bearer token via NM_HUB_TOKEN
```

On the far box (same repo checkout):

```
NM_HUB_URL=http://192.168.1.5:8861 NM_HUB_TOKEN=... \
  python scripts/spawn_remote_box.py
```

Or over a shared database both boxes can open:

```
python scripts/spawn_remote_box.py --db /shared/mesh/nomorals.db
```

Smoke test (one poll round, then exit):

```
python scripts/spawn_remote_box.py --db /shared/mesh/nomorals.db --once
```

## Verification (this VM)

`tests/test_vcpu_spawn.py::TestHubHttpEndToEnd` — a real HTTP hub on
loopback (`serve(..., port=0)`): envelope round-trip over HTTP
(`add` → `{"sum": 9}`), `result()`/`wait_for_result()` over HTTP,
dedupe honoured end to end, unknown jobs raise `TaskNotFound`,
unsupported options raise instead of being dropped.
`TestSpawnRemoteBoxScript` — the script's `--once` run against a
shared DB executes a dispatched envelope and the stored result reads
back `{"sum": 30}`.
