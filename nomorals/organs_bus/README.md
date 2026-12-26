# organs_bus department

Durable organ event bus corporation: `bus.py` (JSONL store,
exactly-once drain, parallel per-topic dispatch, dead letters +
replay, compaction), `lanes.py` (per-topic FIFO lanes, owner
reserve, aging, backpressure), `department.py` (specialists,
metrics, health, learning/evolution, QA, standalone proof).

Standalone: `python -m nomorals.organs_bus [demo|doctor|health|json]`
Docs: `docs/ORGANS_BUS.md`

Wave 9: lanes spawn threads lazily (wide owner-unlimited sizing
no longer eagerly creates hundreds of threads), non-finite
priorities are rejected (rank/starvation safety), negative aging
clamps to 0, cancelled jobs count as cancelled (not handler
failure), shutdown from a worker thread cannot self-join deadlock.

Wave 250: parity query (`query.py`) — one validated composition
for CLI (`python -m nomorals.organs_bus status|pending|dead|…`,
legacy `demo|doctor|health|json` shapes preserved), brain tool
(`organs_bus_department`, legacy shapes preserved) and
`GET/POST /v1/devon/organs_bus`. Paged status/home/actions/help/
specialists/topics/pending/dead/event/audit/triage/retention/
replay_plan/metrics/learning/targets/capabilities/health reads
create nothing (absent store reads empty, never instantiated);
publish/publish_many/drain/dispatch/dead_letter/replay/compact/
release/qa/plain-words command writes and payload-bearing reads
are POST-only, GET strips reply/items/content. Corrupt
log/state/dead-letter store is unavailable quarantined-by-name,
never emptied; symlinked store refused; blank `NM_HOME` never
resolves to the cwd; garbage/bare-string/`"false"` types refused
by name before any store is touched; falsy-zero (priority 0,
owner false, `max_pending=0`/`workers=0` unlimited) keeps its
meaning; no path/secret/id/caller echo in errors.
