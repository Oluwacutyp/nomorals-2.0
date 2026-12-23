# Offline department

Store-and-forward when connectivity drops: nothing is silently
dropped, nothing pretends to have succeeded.

## Specialists

- `matrix.py` — degraded-capability matrix as data: every feature's
  offline level (`full` / `degraded` / `unavailable`), `explain()`
  for gates, `register_feature()` for owner/organs to declare new
  posture, `validate_matrix()` QA. Unknown features fail closed.
- `queue.py` — durable FIFO action queue (`queue.json` + `.bak`
  mirror, atomic fsync writes, corrupt-byte quarantine with
  save-refusal, per-root lock so parallel enqueues lose nothing,
  idempotency-key dedupe, `enqueue_many`/`update_many` one-
  transaction batches, `requeue_failed`, `prune`, `stats`/`doctor`).
- `sync.py` — merge engine: version-checked apply, conflicts
  recorded (never clobbered), `preview()`, `resolve_conflict()`
  (`retry` rebase / `force` owner override / `drop` named),
  retry-with-backoff, and `sync(workers=N)` parallel per-entity
  lanes (same entity exact FIFO, independent entities parallel;
  default `workers=1` is the original global-FIFO contract).
  Every drain records true-label department learning.
- `tools.py` — registry tool + CLI surface (`offline_queue`,
  `offline_department`; coordinator wires `register`).
- `department.py` — corporation organ: specialists registry,
  PriorityLaneExecutor lanes (per-key FIFO, reserved owner lane,
  aging, backpressure; `NM_OFFLINE_WORKERS`, `0` = unlimited),
  metrics/health, learning stats, QA, standalone proof.

## Standalone

```sh
python -m nomorals.offline demo     # proof: batch queue, parallel sync, QA
python -m nomorals.offline doctor   # QA + health
python -m nomorals.offline.tools stats --root /tmp/offline
```

Capability is invariant across profiles: a small terminal gets the
same queue/matrix/sync, narrower lanes only. The host
(`agents/offline_host.py`) owns appliers and connectivity
observation; this department never phones home or polls.
