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
  `people_department`; coordinator wires `register`),
  delegating to the composed query with legacy shapes rebuilt.
- `query.py` — composed parity query (wave 232): `people_query`,
  31 actions (status/home/actions/list/search/show/closeness/
  distribution/reconnect/graph/neighbours/path/duplicates/
  config/capabilities/doctor/health/metrics/learning/lanes/
  department/qa reads paged, creating nothing; add/note/link/
  gift/obligation/obligation_status/merge/import/export
  POST-only) behind `GET/POST /v1/devon/people`, with the brain
  `people` tool, `nm people` CLI and `/people` chat board
  (Telegram + WhatsApp) delegating. Validation before the
  store; ambiguous refs named; corrupt store quarantined by
  name; owner-context scoping fail-closed.
- `department.py` — corporation organ: specialists registry,
  PriorityLaneExecutor lanes (per-key FIFO, reserved owner lane,
  aging, backpressure; `NM_PEOPLE_WORKERS`, `0` = unlimited),
  metrics/health, learning stats, QA, standalone proof.

## Standalone

```sh
python -m nomorals.people demo
python -m nomorals.people.tools status --db-path /tmp/people.sqlite
/people list            # chat (Telegram + WhatsApp)
/people status
nm people list          # CLI twin
```
