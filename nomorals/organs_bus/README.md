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
