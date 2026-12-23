# Organs Bus Department (`organs_bus`)

The `organs_bus` department is how organs talk: durable events,
parallel per-topic dispatch, no head-of-line blocking. It is a
complete corporation, not a queue with a file attached.

## Specialists (`organs_bus` pipeline)

| Specialist | Module | Responsibility |
|---|---|---|
| durable_store | `nomorals.organs_bus.bus` | JSONL store, fsync publish, exactly-once drain, state sidecar, compaction, corrupt-state quarantine |
| lanes | `nomorals.organs_bus.lanes` | parallel per-topic FIFO pub/sub lanes, owner reserve lane, aging, backpressure |
| dispatch | `nomorals.organs_bus.bus` | subscribe registry, parallel dispatch pipeline, retry/backoff, dead-lettering |
| dead_letter | `nomorals.organs_bus.bus` | poison isolation, review, replay/recovery |
| sqlite_bridge | `nomorals.organs` | sqlite/persisted/both backends behind one emit/drain API; composition-root wiring |
| corporation | `nomorals.organs_bus.department` | specialists registry, metrics, health, learning/evolution, QA, standalone proof |

Pipeline: intake (publish/publish_many, per-topic sequence) →
lanes → dispatch → dead_letter → learning → qa.

## Delivery semantics (`organs_bus`)

- `drain` — exactly once per bus state, marked consumed durably
  before returning.
- `drain_and_handle` — serial at-least-once, exactly-once
  completion, dead-letter after `max_attempts`.
- `dispatch` — parallel pub/sub: topics concurrent, per-topic
  FIFO ordering, slow/poison topic never blocks another, owner
  events on the reserved owner lane, aging against starvation,
  retry with backoff, then dead-letter. Unrouted events stay
  pending and are reported, never dropped.
- `dead_letter_review` / `replay_dead_letters` — review poison
  with reasons; replay re-drives after the cause is fixed.
- `compact` — atomic log rewrite keeping only pending; consumed
  ids stay in state so nothing resurrects.
- Corrupt state sidecar: quarantined to `.corrupt`, cursor reset
  degrades toward redelivery, never loss.

## Speed, backpressure, owner override (`organs_bus`)

`publish_many` is one fsync per batch. Log/state reads are cached
against file signatures. Lane width is profile-aware (runtime tune
sizing injected by `nomorals.organs`); capability is invariant,
only width adapts. Owner overrides are unlimited:
`NM_ORGANS_BUS_WORKERS`, `NM_ORGANS_BUS_MAX_PENDING` (`0` =
unlimited, the default). Bounded backpressure raises `BusFull` /
`LaneFull` instead of silently dropping; owner events bypass.

## Learning (`organs_bus`)

Every outcome, success AND failure, records under its true label
(errored=failure, denied=access path, stale=failure, permission
never success). The department is a layer-0 leaf, so
`nomorals.organs` injects `core.department_learning.record_outcome`
plus stats/targets consumption at boot; unwired forwarding is
reported honestly (`forward_unwired`), local ledger still counts.

## Standalone proof (`organs_bus`)

```bash
python -m nomorals.organs_bus demo    # full proof + speed proof
python -m nomorals.organs_bus doctor  # QA + health
python -m nomorals.organs_bus health
python -m nomorals.organs_bus json
```

The proof publishes across 12 topics plus a deliberately slow
topic, proves per-topic ordering, no head-of-line blocking, owner
wait under saturation, serial-vs-parallel dispatch speedup,
dead-letter/replay, compaction and reopen recovery — isolated
temp home, no credentials, no network.
