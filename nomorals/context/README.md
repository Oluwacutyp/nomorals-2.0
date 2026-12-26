# Context department

Token-budgeted, scope-isolated prompt assembly, run as a complete
corporation: specialists, pipeline lanes, durable snapshots, QA,
metrics, recovery, learning/evolution, and a standalone proof.

## Specialists

| Sub-department | Module | Responsibility |
|---|---|---|
| scope-isolation | `scope.py` | own-room only for group/channel/gated/stranger; owner-private + cross-chat only in an owner DM; labelled owner override; leakage audit |
| engine-assembly | `engine.py` | section assembly, priority/cache/rot ordering, compaction with boundary fingerprints |
| budget | `budget.py` | per-section allocations, profiles, load-bearing never dropped, honest overrun |
| compression | `compress.py` | summarize-then-truncate, pinned keep, explicit omission markers |
| sections | `sections.py` | section unit, priorities, scoped token counters, fingerprints, density |
| snapshots | `snapshots.py` | named save/rewind/restore, scope-stamped, cross-room restore refused, diff/prune |
| cache-planning | `cache.py` | byte-stable prefix, breakpoints, volatility audit |
| waste-detection | `waste.py` | duplicate/stale/low-entropy/oversized, de-overlapped reclaimable |
| caps | `caps.py` | registered `NM_CONTEXT_*` knobs, verified 0-semantics, no hard caps |
| parity-query | `query.py` | one validated parity surface (wave 277) |
| corporation | `department.py` | registry, parallel lanes with owner reserve, health/doctor/QA, proof |

## Parity surface (wave 277)

`nomorals.context.query.context_query` — 38 actions. Catalog reads
(status/home/actions/help/specialists/capabilities/catalog) create
nothing and answer counts only; content, records, filters and
writes are tenant+owner scoped and POST-only at
`GET|POST /v1/devon/context`. `python -m nomorals.context
<action>` (legacy doctor/capabilities/stats/self-test/demo/
speed-proof/status/qa JSON preserved) and the `context_department`
brain tool (legacy health/metrics/learning/qa shapes preserved)
delegate here. There is no `nm` context verb and no chat
`/context` verb in the tree; plain words ride the `command`
action (`context status`, `/context snapshots`).

## State

Snapshots live under `<home>/data/context/snapshots/` (one JSON
file per snapshot, scope-stamped). A missing store reads empty
and reads create nothing; a corrupt snapshot blocks snapshot
reads/writes and is never emptied, overwritten or pruned away by
the parity surface; a symlinked store is refused. Outcomes land
in the shared department-learning ledger under true labels.
