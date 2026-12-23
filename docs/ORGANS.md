# Organs event bus (`nomorals/organs.py`)

How the organs talk to each other: persisted events addressed
organ-to-organ, drained on the recipient's own tick — decoupled
cooperation without import cycles. The durable JSONL lane
corporation behind the persisted backend is `nomorals/organs_bus/`
(see `docs/ORGANS_BUS.md`); this module is the unified surface.

## Corporation in one flat module

- **Direction**: backend selection (`sqlite|persisted|both`) via
  knob/env/`configure_organ_bus`; invalid modes raise loudly.
- **Intake**: validated `emit` / `emit_many` (batch = one
  multi-row INSERT...RETURNING or one fsync; poison entries are
  refused before any write, never half-landed).
- **Routing**: `dispatch` runs destinations concurrently on FIFO
  lanes with fair-share budget rounds (no starvation, total
  claimed never exceeds the limit) and a reserved owner lane that
  never queues behind background work.
- **State**: sqlite `organ_events` (`consumed` 0 pending /
  1 consumed / 2 dead-lettered) and/or the persisted JSONL bus.
  `both` merges persisted-only events into drain/pending without
  double-counting mirrors or consuming-then-dropping overflow.
- **Recovery**: atomic drain claims (one UPDATE...RETURNING; two
  ticks can never double-deliver), bounded `release` retry with
  atomic attempt counting, `dead_letter` + `dead_letter_review` +
  `replay_dead_letters` across backends, `compact` retention that
  never touches pending or dead-lettered events, schema
  self-healing if the table vanishes under a live db object,
  `reset_organ_bus_cache` for replaced/repaired logs.
- **Metrics/health**: `metrics()`, `stats(db)`, `health(db)`,
  `pending_by_dst(db)` (starvation observability), `peek` without
  consuming.
- **Learning**: emit/drain/dispatch/dead-letter outcomes record
  into `core.department_learning` under department `organs` with
  true labels (errored=failure), fail-open;
  `NM_ORGANS_LEARNING=0` disables.
- **QA / standalone proof**: `qa_self_check()`, `self_proof()`,
  `python -m nomorals.organs selftest` — in-memory, no files, no
  credentials, parallel ordering + owner lane + poison recovery
  proven by running.

## Guarantees

Nothing is silently dropped: a crashing handler releases its event
for bounded retry, then it dead-letters for owner review and
replay. Mirror failure in `both` mode is counted and learned from,
never raised over an event that landed in the authoritative store.
No bound here can refuse an owner event.
