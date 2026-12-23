# People department

The identity spine: one durable record per person, closeness
derived from the owner's own actions (frequency + recency + owner
initiation), append-only notes/links/gifts/obligations keyed off
the same `person_id`. History is never deleted; corrections append.

## Specialists

- `store.py` — SQLite spine (WAL + busy-timeout, per-store lock so
  parallel lanes record safely, schema `user_version`, one-query
  batch notes — no N+1 read path), document-store port seam,
  obligation lifecycle (`set_obligation_status`), duplicate merge
  (`merge_people`: counters sum, children re-attach deduped, merge
  noted on both records), export/import (idempotent), `doctor`
  (integrity + counts + orphans).
- `service.py` — the one front door chat/tool/CLI share: resolve,
  list/search/show/add/note, closeness ranking by *fresh*
  (decay-applied) closeness, status, designed rendering.
  Config: `NM_PEOPLE_MAX_RESULTS` / `NM_PEOPLE_MAX_NOTES`
  (0 = unlimited), reconnect thresholds.
- `insights.py` — measurement/graph: closeness distribution,
  reconnect plan with stated reasons, relationship graph
  (degree/components), neighbours, introduction path, duplicate
  candidates for the owner's merge decision.
- `migrate.py` — duck-typed migration from the JSON relationship
  tracker, idempotent, with `migration_preview`.
- `tools.py` — registry tool + CLI surface (`people`,
  `people_department`; coordinator wires `register`).
- `department.py` — corporation organ: specialists registry,
  PriorityLaneExecutor lanes (per-key FIFO, reserved owner lane,
  aging, backpressure; `NM_PEOPLE_WORKERS`, `0` = unlimited),
  metrics/health, learning stats, QA, standalone proof.

## Standalone

```sh
python -m nomorals.people demo
python -m nomorals.people.tools status --db-path /tmp/people.sqlite
```
